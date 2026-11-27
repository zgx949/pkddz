"""测试已确定的带牌步骤，不把 Q-005 待裁决形状认定为合法或非法。"""

from dataclasses import replace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from pkddz.core import CountVec, Move, PatternKind, Rank, RulesConfig, parse
from pkddz.core.patterns import (
    _classify_four_with_distinct_kickers,
    _plane_remainders,
)


@pytest.mark.parametrize(
    "text, kind, main_rank",
    [
        ("333345", PatternKind.FOUR_WITH_TWO_SINGLES, 0),
        ("344445", PatternKind.FOUR_WITH_TWO_SINGLES, 1),
        ("2222XD", PatternKind.FOUR_WITH_TWO_SINGLES, 12),
        ("3333XD", PatternKind.FOUR_WITH_TWO_SINGLES, 0),
        ("33332X", PatternKind.FOUR_WITH_TWO_SINGLES, 0),
        ("33332D", PatternKind.FOUR_WITH_TWO_SINGLES, 0),
        ("33334455", PatternKind.FOUR_WITH_TWO_PAIRS, 0),
        ("33444455", PatternKind.FOUR_WITH_TWO_PAIRS, 1),
        ("3333AA22", PatternKind.FOUR_WITH_TWO_PAIRS, 0),
        ("33442222", PatternKind.FOUR_WITH_TWO_PAIRS, 12),
    ],
    ids=[
        "singles",
        "lower-single",
        "two-jokers",
        "joker-singles",
        "two-small",
        "two-big",
        "pairs",
        "lower-pair",
        "pair-twos",
        "four-twos",
    ],
)
def test_four_with_distinct_kickers_obeys_enable_switch(
    text: str, kind: PatternKind, main_rank: int
) -> None:
    cards = parse(text)
    cfg = RulesConfig()
    assert _classify_four_with_distinct_kickers(cards, cfg) == Move(
        kind, main_rank, 1, cards
    )
    disabled = replace(cfg, allow_four_with_two=False)
    assert _classify_four_with_distinct_kickers(cards, disabled) is None


@pytest.mark.parametrize("text", ["3333", "33334", "3333445", "33344456", "333444"])
def test_distinct_four_step_requires_its_exact_shape(text: str) -> None:
    assert _classify_four_with_distinct_kickers(parse(text), RulesConfig()) is None


@pytest.mark.parametrize(
    "text, length, expected",
    [
        ("33344456", 2, [(1, "56")]),
        ("3334445566", 2, [(1, "5566")]),
        ("333444555678", 3, [(2, "678")]),
        ("333444555", 2, [(1, "555"), (2, "333")]),
        ("3334445556667778", 4, [(3, "7778"), (4, "3338")]),
        ("KKKAAAXD", 2, [(11, "XD")]),
        ("KKKAAA222", 2, [(11, "222")]),
        ("AAA22234", 2, []),
        ("33355567", 2, []),
        ("33334445", 2, []),
        ("3334445556667777", 4, [(3, "7777")]),
        ("333444", 1, []),
        ("333444", 13, []),
    ],
    ids=[
        "single-wings",
        "pair-wings",
        "three-groups",
        "two-windows",
        "q004-two-main-ranks",
        "ace-end",
        "two-outside-main",
        "two-in-main",
        "gap",
        "main-conflict",
        "bomb-shape-left-unjudged",
        "too-short",
        "too-long",
    ],
)
def test_plane_body_extraction_does_not_decide_wing_legality(
    text: str, length: int, expected: list[tuple[int, str]]
) -> None:
    expected_counts = [(rank, parse(wings)) for rank, wings in expected]
    assert _plane_remainders(parse(text), length, RulesConfig()) == expected_counts


def test_main_rank_conflict_switch_only_controls_body_extraction() -> None:
    cards = parse("33334445")
    cfg = RulesConfig(kicker_same_rank_as_main=True)
    assert _plane_remainders(cards, 2, cfg) == [(int(Rank.FOUR), parse("35"))]
    assert _plane_remainders(cards, 2, RulesConfig()) == []


@given(
    normal_counts=st.lists(st.integers(0, 4), min_size=13, max_size=13),
    length=st.integers(2, 12),
    allow_same_rank=st.booleans(),
)
def test_plane_body_subtraction_conserves_cards(
    normal_counts: list[int], length: int, *, allow_same_rank: bool
) -> None:
    cards: CountVec = (*normal_counts, 1, 1)
    cfg = RulesConfig(kicker_same_rank_as_main=allow_same_rank)
    remainders = _plane_remainders(cards, length, cfg)
    assert len({rank for rank, _ in remainders}) == len(remainders)
    for main_rank, remainder in remainders:
        _assert_body_conservation(cards, remainder, main_rank, length, cfg)


def _assert_body_conservation(
    cards: CountVec, remainder: CountVec, main_rank: int, length: int, cfg: RulesConfig
) -> None:
    body = range(main_rank - length + 1, main_rank + 1)
    assert main_rank <= Rank.ACE
    assert sum(cards) - sum(remainder) == 3 * length
    assert all(count >= 0 for count in remainder)
    removed = dict.fromkeys(body, 3)
    restored = tuple(
        count + removed.get(rank, 0) for rank, count in enumerate(remainder)
    )
    assert restored == cards
    if not cfg.kicker_same_rank_as_main:
        assert all(remainder[rank] == 0 for rank in body)
