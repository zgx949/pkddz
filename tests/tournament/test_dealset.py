"""Q-008 schema1、确定性、具体牌守恒及 CLI 的离线验收。"""

from __future__ import annotations

import hashlib
import itertools
import json
from contextlib import chdir
from dataclasses import FrozenInstanceError, replace
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from typer.testing import CliRunner

from pkddz import __version__
from pkddz.cli import app
from pkddz.tournament import (
    Deal,
    DealSet,
    canonical_bytes,
    create_dealset,
    dealset_id,
    load_dealset,
)

# 独立按 Q-008 的 Random("T-13") 连续洗两副，固定完整字节与哈希以防算法漂移。
GOLDEN_BYTES = (
    b'{"count":2,"deals":[{"bottom":[2,12,46],"hands":'
    b"[[5,10,20,21,25,26,28,31,34,36,40,43,44,45,49,51,53],"
    b"[1,3,6,8,9,11,15,17,19,22,33,35,37,42,47,50,52],"
    b"[0,4,7,13,14,16,18,23,24,27,29,30,32,38,39,41,48]],"
    b'"idx":0,"landlord_seat":0},{"bottom":[6,31,53],"hands":'
    b"[[2,3,4,9,10,11,13,15,18,27,34,37,38,39,43,48,51],"
    b"[1,8,12,17,19,22,24,25,28,32,33,36,42,44,45,49,52],"
    b"[0,5,7,14,16,20,21,23,26,29,30,35,40,41,46,47,50]],"
    b'"idx":1,"landlord_seat":0}],"seed":"T-13","version":1}'
)
GOLDEN_ID = "4371c870052136b2fe422092ac350e248ed193c2129849f893a4fe38cc58eea1"


def _assert_sorted_ids(cards: tuple[int, ...]) -> None:
    assert tuple(sorted(cards)) == cards
    assert all(type(card) is int for card in cards)


def _assert_allocation(deal: Deal) -> None:
    assert deal.landlord_seat == 0
    assert tuple(map(len, deal.hands)) == (17, 17, 17)
    assert len(deal.bottom) == 3
    for hand in (*deal.hands, deal.bottom):
        _assert_sorted_ids(hand)
    cards = (*itertools.chain.from_iterable(deal.hands), *deal.bottom)
    assert len(cards) == len(set(cards)) == 54
    assert set(cards) == set(range(54))
    assert set(deal.bottom).isdisjoint(itertools.chain.from_iterable(deal.hands))
    # 这里只验证与 Dealt 的转换关系，不依赖或实现引擎。
    dealt_hands = ((*deal.hands[0], *deal.bottom), *deal.hands[1:])
    assert tuple(map(len, dealt_hands)) == (20, 17, 17)
    assert set(deal.bottom) <= set(dealt_hands[0])
    assert len(set(itertools.chain.from_iterable(dealt_hands))) == 54


def _write_payload(directory: Path, payload: object) -> Path:
    content = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    target = directory / f"{hashlib.sha256(content).hexdigest()}.json"
    target.write_bytes(content)
    return target


def test_frozen_shuffle_schema_and_hash_vector() -> None:
    ds = create_dealset("T-13", 2)
    assert canonical_bytes(ds) == GOLDEN_BYTES
    assert dealset_id(ds) == GOLDEN_ID
    assert hashlib.sha256(GOLDEN_BYTES).hexdigest() == GOLDEN_ID
    assert ds.deals[0].bottom == (2, 12, 46)
    assert ds.deals[1].bottom == (6, 31, 53)


@given(seed=st.text(max_size=80), count=st.integers(min_value=1, max_value=20))
def test_seeded_deals_conserve_cards_and_repeat(seed: str, count: int) -> None:
    ds = create_dealset(seed, count)
    assert ds.seed == seed
    assert len(ds.deals) == count
    assert tuple(deal.idx for deal in ds.deals) == tuple(range(count))
    for deal in ds.deals:
        _assert_allocation(deal)
    repeated = create_dealset(seed, count)
    assert ds == repeated
    assert canonical_bytes(ds) == canonical_bytes(repeated)
    assert dealset_id(ds) == hashlib.sha256(canonical_bytes(ds)).hexdigest()


@pytest.mark.parametrize("seed", ["", "1", "01", " 中文种子 🃏\n", "a\tb"])
def test_seed_text_is_preserved_and_utf8_is_unescaped(seed: str) -> None:
    content = canonical_bytes(create_dealset(seed, 1))
    payload = json.loads(content)
    assert payload["seed"] == seed
    assert set(payload) == {"version", "seed", "count", "deals"}
    assert content == json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    assert not content.endswith(b"\n")


def test_seed_and_count_affect_content_without_reseeding_each_deal() -> None:
    short = create_dealset("T-13", 1)
    longer = create_dealset("T-13", 3)
    other_seed = create_dealset("T-14", 3)
    assert longer.deals[:1] == short.deals
    assert longer.deals[:2] == create_dealset("T-13", 2).deals
    assert longer.deals != other_seed.deals
    assert len({dealset_id(short), dealset_id(longer), dealset_id(other_seed)}) == 3


@pytest.mark.parametrize("count", [0, -1, True, False, 1.5, "2", None])
def test_create_rejects_nonpositive_or_noninteger_counts(count: object) -> None:
    with pytest.raises(ValueError):
        create_dealset("seed", count)


@pytest.mark.parametrize("seed", [1, True, b"seed", None])
def test_create_requires_text_seed(seed: object) -> None:
    with pytest.raises(ValueError):
        create_dealset(seed, 1)


def test_models_are_frozen_and_canonicalization_does_not_mutate() -> None:
    ds = create_dealset("T-13", 2)
    deal = ds.deals[0]
    reversed_deal = replace(
        deal,
        hands=tuple(tuple(reversed(hand)) for hand in deal.hands),
        bottom=tuple(reversed(deal.bottom)),
    )
    reordered = replace(ds, deals=(reversed_deal, ds.deals[1]))
    assert canonical_bytes(reordered) == GOLDEN_BYTES
    assert reordered.deals[0] == reversed_deal
    with pytest.raises(FrozenInstanceError):
        ds.seed = "replacement"
    with pytest.raises(FrozenInstanceError):
        deal.idx = 1


@pytest.mark.parametrize(
    "field,value",
    [
        ("idx", -1),
        ("idx", True),
        ("landlord_seat", 1),
        ("landlord_seat", False),
        ("hands", []),
        ("hands", ((), ())),
        ("bottom", ()),
        ("bottom", [2, 12, 46]),
        ("bottom", (2, 12, 12)),
        ("bottom", (-1, 12, 46)),
        ("bottom", (54, 12, 46)),
        ("bottom", (False, 12, 46)),
        ("bottom", (2.0, 12, 46)),
        ("bottom", (5, 12, 46)),
    ],
)
def test_invalid_deal_models_are_rejected(field: str, value: object) -> None:
    with pytest.raises(ValueError):
        replace(create_dealset("T-13", 1).deals[0], **{field: value})


def test_duplicate_across_hands_and_bottom_already_merged_are_rejected() -> None:
    deal = create_dealset("T-13", 1).deals[0]
    duplicate = (deal.hands[1][0], *deal.hands[0][1:])
    with pytest.raises(ValueError):
        replace(deal, hands=(duplicate, *deal.hands[1:]))
    with pytest.raises(ValueError):
        replace(deal, hands=((*deal.hands[0], *deal.bottom), *deal.hands[1:]))


@pytest.mark.parametrize("deals", [(), [], (None,)])
def test_dealset_requires_nonempty_immutable_deals(deals: object) -> None:
    with pytest.raises(ValueError):
        DealSet("seed", deals)


def test_dealset_rejects_nontext_seed_and_noncontiguous_indices() -> None:
    ds = create_dealset("T-13", 2)
    with pytest.raises(ValueError):
        replace(ds, seed=1)
    with pytest.raises(ValueError):
        replace(ds, deals=tuple(reversed(ds.deals)))


def test_load_round_trip_and_independent_hash(tmp_path: Path) -> None:
    target = tmp_path / f"{GOLDEN_ID}.json"
    target.write_bytes(GOLDEN_BYTES)
    ds = load_dealset(target)
    assert ds == create_dealset("T-13", 2)
    assert load_dealset(str(target)) == ds
    assert canonical_bytes(ds) == target.read_bytes()
    assert target.stem == hashlib.sha256(target.read_bytes()).hexdigest()


@pytest.mark.parametrize(
    "field,value",
    [
        ("version", 2),
        ("version", True),
        ("count", 1),
        ("count", True),
        ("count", 0),
        ("seed", 7),
        ("deals", []),
        ("deals", {}),
        ("extra", "unfrozen"),
    ],
)
def test_load_rejects_invalid_envelope(
    tmp_path: Path, field: str, value: object
) -> None:
    payload = json.loads(GOLDEN_BYTES)
    payload[field] = value
    with pytest.raises(ValueError):
        load_dealset(_write_payload(tmp_path, payload))


@pytest.mark.parametrize("field", ["version", "seed", "count", "deals"])
def test_load_rejects_missing_fields(tmp_path: Path, field: str) -> None:
    payload = json.loads(GOLDEN_BYTES)
    del payload[field]
    with pytest.raises(ValueError):
        load_dealset(_write_payload(tmp_path, payload))


@pytest.mark.parametrize(
    "field,value",
    [
        ("idx", 1),
        ("idx", False),
        ("hands", [[0], [], []]),
        ("hands", [17, 17, 17]),
        ("bottom", [2, 12, 5]),
        ("bottom", [2, 12, True]),
        ("bottom", [2, 12, "46"]),
        ("bottom", [2, 12, 54]),
        ("landlord_seat", 1),
        ("extra", None),
    ],
)
def test_load_rejects_invalid_deals(tmp_path: Path, field: str, value: object) -> None:
    payload = json.loads(GOLDEN_BYTES)
    payload["deals"][0][field] = value
    with pytest.raises(ValueError):
        load_dealset(_write_payload(tmp_path, payload))


@pytest.mark.parametrize("content", [b"{", b"null", b"[]", b"\xff"])
def test_load_rejects_malformed_json(tmp_path: Path, content: bytes) -> None:
    target = tmp_path / f"{GOLDEN_ID}.json"
    target.write_bytes(content)
    with pytest.raises(ValueError):
        load_dealset(target)


@pytest.mark.parametrize("filename", ["wrong.json", f"{GOLDEN_ID}.txt"])
def test_load_rejects_wrong_filename(tmp_path: Path, filename: str) -> None:
    target = tmp_path / filename
    target.write_bytes(GOLDEN_BYTES)
    with pytest.raises(ValueError, match="SHA-256"):
        load_dealset(target)


def test_load_detects_content_tampering_and_noncanonical_bytes(tmp_path: Path) -> None:
    target = tmp_path / f"{GOLDEN_ID}.json"
    target.write_bytes(GOLDEN_BYTES.replace(b"T-13", b"T-14"))
    with pytest.raises(ValueError, match="SHA-256"):
        load_dealset(target)
    target.write_bytes(GOLDEN_BYTES + b"\n")
    with pytest.raises(ValueError, match="规范"):
        load_dealset(target)


def test_cli_create_is_repeatable_and_uses_requested_directory(tmp_path: Path) -> None:
    output_dir = tmp_path / "nested" / "dealsets"
    args = [
        "dealset",
        "create",
        "--seed",
        "T-13",
        "--count",
        "2",
        "--out-dir",
        str(output_dir),
    ]
    runner = CliRunner()
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    target = output_dir / f"{GOLDEN_ID}.json"
    assert result.output.strip() == f"{GOLDEN_ID} {target}"
    assert target.read_bytes() == GOLDEN_BYTES
    assert load_dealset(target) == create_dealset("T-13", 2)
    repeated = runner.invoke(app, args)
    assert repeated.exit_code == 0
    assert repeated.output == result.output
    assert list(output_dir.iterdir()) == [target]
    assert target.read_bytes() == GOLDEN_BYTES


def test_cli_default_directory_and_unicode_seed(tmp_path: Path) -> None:
    runner = CliRunner()
    with chdir(tmp_path):
        result = runner.invoke(
            app, ["dealset", "create", "--seed", "中文", "--count", "2"]
        )
        assert result.exit_code == 0, result.output
        files = list(Path("data/dealsets").glob("*.json"))
        assert len(files) == 1
        assert load_dealset(files[0]) == create_dealset("中文", 2)
        assert "中文".encode() in files[0].read_bytes()


@pytest.mark.parametrize(
    "options",
    [
        [],
        ["--seed", "s"],
        ["--count", "2"],
        ["--seed", "s", "--count", "0"],
        ["--seed", "s", "--count", "-1"],
        ["--seed", "s", "--count", "no"],
    ],
)
def test_cli_rejects_invalid_inputs_without_writing(
    tmp_path: Path, options: list[str]
) -> None:
    output_dir = tmp_path / "unused"
    result = CliRunner().invoke(
        app, ["dealset", "create", *options, "--out-dir", str(output_dir)]
    )
    assert result.exit_code == 2
    assert not output_dir.exists()


def test_cli_reports_output_io_error(tmp_path: Path) -> None:
    output_file = tmp_path / "file"
    output_file.write_text("existing", encoding="utf-8")
    result = CliRunner().invoke(
        app,
        [
            "dealset",
            "create",
            "--seed",
            "s",
            "--count",
            "1",
            "--out-dir",
            str(output_file),
        ],
    )
    assert result.exit_code == 1
    assert "无法写入牌组集" in result.output
    assert output_file.read_text(encoding="utf-8") == "existing"


@pytest.mark.parametrize(
    "command,code,message",
    [
        ("version", 0, __version__),
        ("run", 2, "T-15"),
        ("stats", 2, "统计参数无效"),
        ("export", 2, "T-08"),
        ("serve", 2, "T-22/T-24"),
    ],
)
def test_other_cli_commands_keep_existing_behavior(
    command: str, code: int, message: str
) -> None:
    result = CliRunner().invoke(app, [command])
    assert result.exit_code == code
    assert message in result.output
