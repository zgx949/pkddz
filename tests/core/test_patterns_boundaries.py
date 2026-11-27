"""完整 classify 入口的地方规则、多解、坏向量和生成性质测试。"""

from itertools import product

import pytest
from hypothesis import given
from hypothesis import strategies as st

from pkddz.core import (
    RANK_SYMBOLS,
    CountVec,
    Move,
    PatternKind,
    Rank,
    RulesConfig,
    classify,
    parse,
    to_text,
)

WING_CASES = [
    ("33344456", PatternKind.PLANE_WITH_SINGLES, 1, 2),
    ("33344455", PatternKind.PLANE_WITH_SINGLES, 1, 2),
    ("333444XD", PatternKind.PLANE_WITH_SINGLES, 1, 2),
    ("3334442X", PatternKind.PLANE_WITH_SINGLES, 1, 2),
    ("3334442D", PatternKind.PLANE_WITH_SINGLES, 1, 2),
    ("333444555678", PatternKind.PLANE_WITH_SINGLES, 2, 3),
    ("333444555677", PatternKind.PLANE_WITH_SINGLES, 2, 3),
    ("3334445556667778", PatternKind.PLANE_WITH_SINGLES, 4, 4),
    ("QQQKKKAAAXD2", PatternKind.PLANE_WITH_SINGLES, 11, 3),
    ("QQQKKKAAA222", PatternKind.PLANE_WITH_SINGLES, 11, 3),
    ("JJJQQQKKKAAA2223", PatternKind.PLANE_WITH_SINGLES, 11, 4),
    ("3334445566", PatternKind.PLANE_WITH_PAIRS, 1, 2),
    ("333444AA22", PatternKind.PLANE_WITH_PAIRS, 1, 2),
    ("JJJQQQKKAA", PatternKind.PLANE_WITH_PAIRS, 9, 2),
    ("KKKAAA2233", PatternKind.PLANE_WITH_PAIRS, 11, 2),
    ("333444555667788", PatternKind.PLANE_WITH_PAIRS, 2, 3),
    ("333444555666778899TT", PatternKind.PLANE_WITH_PAIRS, 3, 4),
    ("333344", PatternKind.FOUR_WITH_TWO_SINGLES, 0, 1),
    ("222233", PatternKind.FOUR_WITH_TWO_SINGLES, 12, 1),
]


@pytest.mark.parametrize(
    "text, kind, main_rank, length", WING_CASES, ids=[case[0] for case in WING_CASES]
)
def test_default_wing_shapes(
    text: str, kind: PatternKind, main_rank: int, length: int
) -> None:
    cards = parse(text)
    move = classify(cards, RulesConfig())
    assert move == Move(kind, main_rank, length, cards)
    assert move.text == to_text(cards)


@pytest.mark.parametrize(
    "text",
    [
        "3334445556",
        "3334445555",
        "33334444",
        "33334445",
        "3334445",
        "333444567",
        "33355567",
        "AAA2223344",
        "33344455X2",
        "333344456",
        "3334445556667777",
        "33344455XD",
        "333344XD",
        "333XD",
        "33456",
        "3334444",
        "3333444",
        "3334445556677",
        "333444556",
        "333344445566",
    ],
)
def test_default_rejects_invalid_wing_shapes(text: str) -> None:
    assert classify(parse(text), RulesConfig()) is None


@pytest.mark.parametrize(
    "vec",
    [
        pytest.param(None, id="none"),
        pytest.param([0] * 15, id="mutable-list"),
        pytest.param("3", id="text"),
        pytest.param((0,) * 14, id="short"),
        pytest.param((0,) * 16, id="long"),
        pytest.param((-1,) + (0,) * 14, id="negative"),
        pytest.param((5,) + (0,) * 14, id="fifth-regular-card"),
        pytest.param((0,) * 13 + (2, 0), id="second-small-joker"),
        pytest.param((0,) * 14 + (2,), id="second-big-joker"),
        pytest.param((True,) + (0,) * 14, id="boolean"),
        pytest.param((1.0,) + (0,) * 14, id="float"),
        pytest.param(("1",) + (0,) * 14, id="text-count"),
        pytest.param((None,) + (0,) * 14, id="missing-count"),
        pytest.param((Rank.FOUR,) + (0,) * 14, id="enum-count"),
    ],
)
def test_malformed_vectors_return_none(vec: object) -> None:
    assert classify(vec, RulesConfig()) is None


@pytest.mark.parametrize(
    "same, bomb, four, rocket", list(product((False, True), repeat=4))
)
def test_all_rule_switch_combinations(
    *, same: bool, bomb: bool, four: bool, rocket: bool
) -> None:
    cfg = RulesConfig(
        kicker_same_rank_as_main=same,
        plane_wings_allow_bomb_cards=bomb,
        allow_four_with_two=four,
        allow_rocket_as_pair_kicker=rocket,
    )
    _assert_configured("333XD", cfg, PatternKind.TRIPLE_WITH_PAIR, enabled=rocket)
    _assert_configured("33344455XD", cfg, PatternKind.PLANE_WITH_PAIRS, enabled=rocket)
    _assert_configured(
        "333344XD", cfg, PatternKind.FOUR_WITH_TWO_PAIRS, enabled=four and rocket
    )
    _assert_configured("333344", cfg, PatternKind.FOUR_WITH_TWO_SINGLES, enabled=four)
    _assert_configured("33334455", cfg, PatternKind.FOUR_WITH_TWO_PAIRS, enabled=four)
    _assert_configured("33334445", cfg, PatternKind.PLANE_WITH_SINGLES, enabled=same)
    _assert_configured("33334444", cfg, PatternKind.PLANE_WITH_SINGLES, enabled=same)
    _assert_configured(
        "3334445556667777", cfg, PatternKind.PLANE_WITH_SINGLES, enabled=bomb or same
    )
    assert classify(parse("3334445555"), cfg) is None
    assert classify(parse("333444XD"), cfg).kind == PatternKind.PLANE_WITH_SINGLES
    assert classify(parse("3333"), cfg).kind == PatternKind.BOMB
    assert classify(parse("XD"), cfg).kind == PatternKind.ROCKET


def _assert_configured(
    text: str, cfg: RulesConfig, kind: PatternKind, *, enabled: bool
) -> None:
    move = classify(parse(text), cfg)
    if not enabled:
        assert move is None
        return
    assert move is not None
    assert move.kind == kind


@pytest.mark.parametrize(
    "text, cfg, kind, main_rank, length",
    [
        ("333444555666", RulesConfig(), PatternKind.PLANE, 3, 4),
        ("3334445556667778", RulesConfig(), PatternKind.PLANE_WITH_SINGLES, 4, 4),
        (
            "33334444",
            RulesConfig(kicker_same_rank_as_main=True),
            PatternKind.PLANE_WITH_SINGLES,
            1,
            2,
        ),
        (
            "3334445556667777",
            RulesConfig(plane_wings_allow_bomb_cards=True),
            PatternKind.PLANE_WITH_SINGLES,
            3,
            4,
        ),
        (
            "3334445556667777",
            RulesConfig(kicker_same_rank_as_main=True),
            PatternKind.PLANE_WITH_SINGLES,
            4,
            4,
        ),
        (
            "3334445556667777",
            RulesConfig(
                kicker_same_rank_as_main=True, plane_wings_allow_bomb_cards=True
            ),
            PatternKind.PLANE_WITH_SINGLES,
            4,
            4,
        ),
    ],
    ids=[
        "bare-before-wings",
        "highest-of-two-bodies",
        "main-cards-in-wings",
        "bomb-only-lower-body",
        "alternate-body-without-bomb",
        "both-switches-highest",
    ],
)
def test_public_q004_resolution(text, cfg, kind, main_rank, length) -> None:
    cards = parse(text)
    expected = Move(kind, main_rank, length, cards)
    assert classify(cards, cfg) == expected
    assert classify(parse(text[::-1]), cfg) == expected
    assert classify(cards, cfg) == expected


@st.composite
def _unambiguous_planes(draw) -> tuple[CountVec, PatternKind, int, int]:
    length = draw(st.integers(2, 4))
    start = draw(st.integers(0, 12 - length))
    pairs = draw(st.booleans())
    wing_count = 1
    kind = PatternKind.PLANE_WITH_SINGLES
    wing_limit = 15
    if pairs:
        wing_count = 2
        kind = PatternKind.PLANE_WITH_PAIRS
        wing_limit = 13
    body = range(start, start + length)
    outside = [rank for rank in range(wing_limit) if rank not in body]
    wings = draw(
        st.lists(
            st.sampled_from(outside), min_size=length, max_size=length, unique=True
        )
    )
    counts = [0] * 15
    for rank in body:
        counts[rank] = 3
    for rank in wings:
        counts[rank] = wing_count
    return tuple(counts), kind, start + length - 1, length


@given(case=_unambiguous_planes())
def test_generated_planes_have_expected_body_and_preserve_counts(case) -> None:
    cards, kind, main_rank, length = case
    move = classify(cards, RulesConfig())
    assert move == Move(kind, main_rank, length, cards)
    assert move.cards is cards
    assert classify(parse(move.text), RulesConfig()) == move
    assert move.text == "".join(
        symbol * count for symbol, count in zip(RANK_SYMBOLS, cards, strict=True)
    )


@given(case=_unambiguous_planes())
def test_relaxing_wing_restrictions_preserves_legality(case) -> None:
    cards, _, _, _ = case
    relaxed = RulesConfig(
        kicker_same_rank_as_main=True,
        plane_wings_allow_bomb_cards=True,
        allow_rocket_as_pair_kicker=True,
    )
    assert classify(cards, relaxed) is not None
