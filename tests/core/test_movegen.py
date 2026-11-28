"""T-04 的精确集合、规范分类、独立子集参考和守恒性质验收。"""

from itertools import product

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from pkddz.core import (
    EMPTY_COUNTS,
    CountVec,
    Move,
    PatternKind,
    RulesConfig,
    can_beat,
    classify,
    legal_moves,
    parse,
)

CONFIGURATIONS = [
    RulesConfig(
        kicker_same_rank_as_main=same,
        plane_wings_allow_bomb_cards=bomb,
        allow_four_with_two=four,
        allow_rocket_as_pair_kicker=rocket,
    )
    for same, bomb, four, rocket in product((False, True), repeat=4)
]
RULES = st.sampled_from(CONFIGURATIONS)
PREVIOUS = st.sampled_from(
    [None, "3", "TT", "333", "34567", "334455", "333444", "3333", "XD"]
)


def _move(text: str, cfg: RulesConfig) -> Move:
    move = classify(parse(text), cfg)
    assert move is not None
    return move


def _previous(text: str | None, cfg: RulesConfig) -> Move | None:
    if text is None:
        return None
    return _move(text, cfg)


@pytest.mark.parametrize(
    "hand, previous, expected",
    [
        ("PASS", None, ""),
        ("PASS", "3", "PASS"),
        ("3334", None, "3 4 33 333 3334"),
        ("334455", None, "3 4 5 33 44 55 334455"),
        ("345678", None, "3 4 5 6 7 8 34567 45678 345678"),
        ("333344", None, "3 4 33 44 333 3334 33344 333344 3333"),
        ("XD", None, "X D XD"),
        ("333444", None, "3 4 33 44 333 444 3334 3444 33344 33444 333444"),
        ("333444XD", "33", "PASS 44 XD"),
        ("333444XD", "4", "PASS X D XD"),
        ("33334444XD", "333", "PASS 444 3333 4444 XD"),
        ("33334444XD", "3333", "PASS 4444 XD"),
        ("33334444XD", "4444", "PASS XD"),
        ("33334444XD", "XD", "PASS"),
        ("456789T", "34567", "PASS 45678 56789 6789T"),
        ("34567", "34567", "PASS"),
        ("333444", "444555", "PASS"),
    ],
    ids=[
        "empty-lead",
        "empty-response",
        "triple",
        "pair-run",
        "straight-lengths",
        "four-and-repeated-singles",
        "rocket-lead",
        "bare-plane",
        "pair-response",
        "single-response",
        "triple-and-bombs",
        "larger-bomb",
        "rocket-only",
        "rocket-unbeatable",
        "same-length-straights",
        "equal-cannot-beat",
        "lower-plane",
    ],
)
def test_exact_ordered_actions(hand, previous, expected) -> None:
    cfg = RulesConfig()
    moves = legal_moves(parse(hand), _previous(previous, cfg), cfg)
    assert [move.text for move in moves] == expected.split()


@pytest.mark.parametrize(
    "text, kind, rank, length",
    [
        ("D", PatternKind.SINGLE, 14, 1),
        ("22", PatternKind.PAIR, 12, 1),
        ("222", PatternKind.TRIPLE, 12, 1),
        ("333X", PatternKind.TRIPLE_WITH_SINGLE, 0, 1),
        ("33322", PatternKind.TRIPLE_WITH_PAIR, 0, 1),
        ("3456789TJQKA", PatternKind.STRAIGHT, 11, 12),
        ("33445566778899TTJJQQ", PatternKind.PAIR_STRAIGHT, 9, 10),
        ("333444555666777888", PatternKind.PLANE, 5, 6),
        ("333444555666777889TX", PatternKind.PLANE_WITH_SINGLES, 4, 5),
        ("333444555666778899TT", PatternKind.PLANE_WITH_PAIRS, 3, 4),
        ("2222XD", PatternKind.FOUR_WITH_TWO_SINGLES, 12, 1),
        ("3333AA22", PatternKind.FOUR_WITH_TWO_PAIRS, 0, 1),
        ("2222", PatternKind.BOMB, 12, 1),
        ("XD", PatternKind.ROCKET, 14, 1),
    ],
    ids=str,
)
def test_each_family_and_longest_twenty_card_shapes(text, kind, rank, length):
    cards = parse(text)
    expected = Move(kind, rank, length, cards)
    assert expected in legal_moves(cards, None, RulesConfig())


@pytest.mark.parametrize("cfg", CONFIGURATIONS, ids=str)
@pytest.mark.parametrize(
    "text, enabled",
    [
        ("333XD", "rocket"),
        ("33344455XD", "rocket"),
        ("333344XD", "four_rocket"),
        ("333344", "four"),
        ("33334455", "four"),
        ("33334445", "same"),
        ("33334444", "same"),
        ("3334445556667777", "bomb_or_same"),
        ("33344455", "always"),
        ("333444XD", "always"),
        ("3334445555", "never"),
        ("33344455X2", "never"),
        ("AAA2223344", "never"),
    ],
)
def test_all_switches_and_wing_boundaries(text, enabled, cfg) -> None:
    allowed = {
        "rocket": cfg.allow_rocket_as_pair_kicker,
        "four_rocket": cfg.allow_four_with_two and cfg.allow_rocket_as_pair_kicker,
        "four": cfg.allow_four_with_two,
        "same": cfg.kicker_same_rank_as_main,
        "bomb_or_same": cfg.plane_wings_allow_bomb_cards
        or cfg.kicker_same_rank_as_main,
        "always": True,
        "never": False,
    }
    cards = parse(text)
    matches = [move for move in legal_moves(cards, None, cfg) if move.cards == cards]
    assert bool(matches) == allowed[enabled]
    if matches:
        assert matches == [_move(text, cfg)]


@pytest.mark.parametrize(
    "text, cfg, kind, rank, length",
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
    ],
    ids=[
        "bare-priority",
        "highest-body",
        "main-in-wings",
        "bomb-wings",
        "alternate-body",
    ],
)
def test_canonical_interpretation_is_generated_exactly_once(
    text, cfg, kind, rank, length
):
    cards = parse(text)
    matches = [move for move in legal_moves(cards, None, cfg) if move.cards == cards]
    assert matches == [Move(kind, rank, length, cards)]


def test_response_uses_canonical_shape_before_comparing() -> None:
    cfg = RulesConfig()
    hand = parse("3334445556667778")
    previous = _move("33344455566689TJ", cfg)
    moves = legal_moves(hand, previous, cfg)
    assert _move("3334445556667778", cfg) in moves
    # 12 张裸飞机不能按三组带单解释去压三组裸飞机或带单飞机。
    for text in ("333444555", "333444555678"):
        response = legal_moves(parse("333444555666"), _move(text, cfg), cfg)
        assert not _contains_cards(response, parse("333444555666"))


def _contains_cards(moves: list[Move], cards: CountVec) -> bool:
    return any(move.cards == cards for move in moves)


@pytest.mark.parametrize(
    "hand, kind, expected",
    [
        ("A2XD", PatternKind.SINGLE, "A 2 X D"),
        ("3334455XD", PatternKind.TRIPLE_WITH_PAIR, "33344 33355 333XD"),
        (
            "33344456XD",
            PatternKind.TRIPLE_WITH_SINGLE,
            "3334 3335 3336 333X 333D 3444 4445 4446 444X 444D",
        ),
        (
            "33344456XD",
            PatternKind.PLANE_WITH_SINGLES,
            "33344456 3334445X 3334445D 3334446X 3334446D 333444XD",
        ),
        (
            "33334455XD",
            PatternKind.FOUR_WITH_TWO_SINGLES,
            "333344 333345 33334X 33334D 333355 33335X 33335D 3333XD",
        ),
        (
            "33334455XD",
            PatternKind.FOUR_WITH_TWO_PAIRS,
            "33334455 333344XD 333355XD",
        ),
        (
            "333444556677XD",
            PatternKind.PLANE_WITH_PAIRS,
            "3334445566 3334445577 33344455XD 3334446677 33344466XD 33344477XD",
        ),
    ],
    ids=[
        "numeric-ranks",
        "triple-pairs",
        "main-before-wings",
        "single-wings",
        "repeated-wings",
        "pairs",
        "plane-pairs",
    ],
)
def test_attachment_rank_order_is_numeric(hand, kind, expected):
    cfg = RulesConfig(allow_rocket_as_pair_kicker=True)
    moves = legal_moves(parse(hand), None, cfg)
    assert [move.text for move in moves if move.kind == kind] == expected.split()


def test_every_kind_uses_frozen_declaration_order_and_pass_is_first() -> None:
    cfg = RulesConfig()
    hand = parse("33334444556677889TXD")
    lead = legal_moves(hand, None, cfg)
    assert list(dict.fromkeys(move.kind for move in lead)) == list(PatternKind)[1:]
    response = legal_moves(hand, _move("3", cfg), cfg)
    assert response[0] == _move("PASS", cfg)
    assert PatternKind.PASS not in {move.kind for move in lead}


def _subset_reference(hand: CountVec, prev: Move | None, cfg: RulesConfig) -> set[Move]:
    """独立枚举小手牌的所有计数子集，不使用生产代码的主牌或翅膀生成。"""
    found = set()
    choices = [range(count + 1) for count in hand]
    for cards in product(*choices):
        move = classify(cards, cfg)
        if move is not None and _is_legal_reference(move, prev):
            found.add(move)
    return found


def _is_legal_reference(move: Move, prev: Move | None) -> bool:
    if move.kind == PatternKind.PASS:
        return prev is not None
    return prev is None or can_beat(move, prev)


@pytest.mark.parametrize("cfg", CONFIGURATIONS, ids=str)
@pytest.mark.parametrize(
    "hand", ["3333444455XD", "3334445556667777", "3456789TJQKA2XD"]
)
def test_structured_hands_match_exhaustive_subset_reference(hand, cfg) -> None:
    cards = parse(hand)
    assert set(legal_moves(cards, None, cfg)) == _subset_reference(cards, None, cfg)


def _hand_from_ids(card_ids: list[int]) -> CountVec:
    counts = list(EMPTY_COUNTS)
    for card_id in card_ids:
        rank = card_id // 4
        if card_id >= 52:
            rank = card_id - 39
        counts[rank] += 1
    return tuple(counts)


SMALL_HANDS = st.lists(st.integers(0, 53), unique=True, max_size=10).map(_hand_from_ids)
HANDS = st.lists(st.integers(0, 53), unique=True, max_size=20).map(_hand_from_ids)


@settings(max_examples=150, deadline=None)
@given(hand=SMALL_HANDS, cfg=RULES, previous=PREVIOUS)
def test_small_hands_are_complete_against_all_subsets(hand, cfg, previous) -> None:
    prev = _previous(previous, cfg)
    assert set(legal_moves(hand, prev, cfg)) == _subset_reference(hand, prev, cfg)


@settings(max_examples=150, deadline=None)
@given(hand=HANDS, cfg=RULES, previous=PREVIOUS)
def test_legal_moves_preserve_inputs_are_unique_and_repeatable(hand, cfg, previous):
    prev = _previous(previous, cfg)
    before = (hand, cfg, prev)
    moves = legal_moves(hand, prev, cfg)
    assert len({move.cards for move in moves}) == len(moves)
    assert moves == legal_moves(hand, prev, cfg)
    assert (hand, cfg, prev) == before
    assert sum(move.kind == PatternKind.PASS for move in moves) == int(prev is not None)
    for move in moves:
        _assert_move_conservation(hand, move, prev, cfg)


def _assert_move_conservation(hand, move, prev, cfg) -> None:
    assert classify(move.cards, cfg) == move
    remaining = tuple(
        held - played for held, played in zip(hand, move.cards, strict=True)
    )
    assert all(count >= 0 for count in remaining)
    restored = tuple(
        left + used for left, used in zip(remaining, move.cards, strict=True)
    )
    assert restored == hand
    assert sum(remaining) + sum(move.cards) == sum(hand)
    if move.kind == PatternKind.PASS:
        assert prev is not None
        assert move.cards == EMPTY_COUNTS
    elif prev is not None:
        assert can_beat(move, prev)


def test_invalid_hand_fails_loudly() -> None:
    with pytest.raises(ValueError, match="15"):
        legal_moves((0,) * 14, None, RulesConfig())
