"""覆盖无带牌、普通三带牌的公开入口及 Q-004 选择规则。"""

from dataclasses import FrozenInstanceError
from itertools import permutations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from pkddz.core import (
    RANK_SYMBOLS,
    Move,
    PatternKind,
    Rank,
    RulesConfig,
    classify,
    parse,
)
from pkddz.core.patterns import (
    _classify_plain,
    _classify_triple_with_ordinary_kicker,
    _preferred_plane,
)

EXPECTED_KINDS = (
    "pass",
    "single",
    "pair",
    "triple",
    "triple_with_single",
    "triple_with_pair",
    "straight",
    "pair_straight",
    "plane",
    "plane_with_singles",
    "plane_with_pairs",
    "four_with_two_singles",
    "four_with_two_pairs",
    "bomb",
    "rocket",
)


def _same_rank_cases(kind: PatternKind, count: int, symbols: str) -> list:
    return [
        pytest.param(symbol * count, kind, rank, 1, id=f"{kind}-{symbol}")
        for rank, symbol in enumerate(symbols)
    ]


PLAIN_CASES = [
    *_same_rank_cases(PatternKind.SINGLE, 1, RANK_SYMBOLS),
    *_same_rank_cases(PatternKind.PAIR, 2, RANK_SYMBOLS[:13]),
    *_same_rank_cases(PatternKind.TRIPLE, 3, RANK_SYMBOLS[:13]),
    *_same_rank_cases(PatternKind.BOMB, 4, RANK_SYMBOLS[:13]),
    pytest.param("PASS", PatternKind.PASS, -1, 1, id="pass-sentinel"),
    pytest.param("XD", PatternKind.ROCKET, 14, 1, id="rocket-big-joker-index"),
]

RUN_CASES = [
    ("34567", PatternKind.STRAIGHT, 4, 5),
    ("45678", PatternKind.STRAIGHT, 5, 5),
    ("56789", PatternKind.STRAIGHT, 6, 5),
    ("6789T", PatternKind.STRAIGHT, 7, 5),
    ("789TJ", PatternKind.STRAIGHT, 8, 5),
    ("89TJQ", PatternKind.STRAIGHT, 9, 5),
    ("9TJQK", PatternKind.STRAIGHT, 10, 5),
    ("TJQKA", PatternKind.STRAIGHT, 11, 5),
    ("345678", PatternKind.STRAIGHT, 5, 6),
    ("3456789", PatternKind.STRAIGHT, 6, 7),
    ("3456789T", PatternKind.STRAIGHT, 7, 8),
    ("3456789TJ", PatternKind.STRAIGHT, 8, 9),
    ("3456789TJQ", PatternKind.STRAIGHT, 9, 10),
    ("3456789TJQK", PatternKind.STRAIGHT, 10, 11),
    ("3456789TJQKA", PatternKind.STRAIGHT, 11, 12),
    ("334455", PatternKind.PAIR_STRAIGHT, 2, 3),
    ("445566", PatternKind.PAIR_STRAIGHT, 3, 3),
    ("556677", PatternKind.PAIR_STRAIGHT, 4, 3),
    ("667788", PatternKind.PAIR_STRAIGHT, 5, 3),
    ("778899", PatternKind.PAIR_STRAIGHT, 6, 3),
    ("8899TT", PatternKind.PAIR_STRAIGHT, 7, 3),
    ("99TTJJ", PatternKind.PAIR_STRAIGHT, 8, 3),
    ("TTJJQQ", PatternKind.PAIR_STRAIGHT, 9, 3),
    ("JJQQKK", PatternKind.PAIR_STRAIGHT, 10, 3),
    ("QQKKAA", PatternKind.PAIR_STRAIGHT, 11, 3),
    ("33445566", PatternKind.PAIR_STRAIGHT, 3, 4),
    ("3344556677", PatternKind.PAIR_STRAIGHT, 4, 5),
    ("333444", PatternKind.PLANE, 1, 2),
    ("444555", PatternKind.PLANE, 2, 2),
    ("555666", PatternKind.PLANE, 3, 2),
    ("666777", PatternKind.PLANE, 4, 2),
    ("777888", PatternKind.PLANE, 5, 2),
    ("888999", PatternKind.PLANE, 6, 2),
    ("999TTT", PatternKind.PLANE, 7, 2),
    ("TTTJJJ", PatternKind.PLANE, 8, 2),
    ("JJJQQQ", PatternKind.PLANE, 9, 2),
    ("QQQKKK", PatternKind.PLANE, 10, 2),
    ("KKKAAA", PatternKind.PLANE, 11, 2),
    ("333444555", PatternKind.PLANE, 2, 3),
    ("333444555666", PatternKind.PLANE, 3, 4),
    ("333444555666777", PatternKind.PLANE, 4, 5),
    ("333444555666777888", PatternKind.PLANE, 5, 6),
]


def test_pattern_kind_values_follow_frozen_contract() -> None:
    assert tuple(kind.value for kind in PatternKind) == EXPECTED_KINDS


@pytest.mark.parametrize("text, kind, main_rank, length", PLAIN_CASES)
def test_plain_same_rank_and_special_moves(
    text: str, kind: PatternKind, main_rank: int, length: int
) -> None:
    cards = parse(text)
    assert _classify_plain(cards) == Move(kind, main_rank, length, cards)
    assert classify(cards, RulesConfig()) == Move(kind, main_rank, length, cards)


@pytest.mark.parametrize(
    "text, kind, main_rank, length", RUN_CASES, ids=[case[0] for case in RUN_CASES]
)
def test_runs_use_highest_rank_index_and_contract_length(
    text: str, kind: PatternKind, main_rank: int, length: int
) -> None:
    cards = parse(text)
    move = _classify_plain(cards)
    assert move == Move(kind, main_rank, length, cards)
    assert move.text == text
    assert classify(cards, RulesConfig()) == move


@pytest.mark.parametrize(
    "text",
    [
        "34",
        "345",
        "3456",
        "34568",
        "334567",
        "345677",
        "JQKA2",
        "QKA2X",
        "KA2",
        "A2345",
        "23456",
        "3456X",
        "3456D",
        "3344",
        "334466",
        "3344555",
        "JJQQKKAA22",
        "KKAA22",
        "AA22XD",
        "333555",
        "QQQAAA",
        "KKKAAA222",
        "AAA222",
        "3334445556",
        "33334444",
        "33334",
        "333XD",
    ],
)
def test_rejects_invalid_patterns(text: str) -> None:
    assert classify(parse(text), RulesConfig()) is None


@pytest.mark.parametrize(
    "text, kind, main_rank",
    [
        ("3334", PatternKind.TRIPLE_WITH_SINGLE, 0),
        ("3444", PatternKind.TRIPLE_WITH_SINGLE, 1),
        ("3332", PatternKind.TRIPLE_WITH_SINGLE, 0),
        ("333X", PatternKind.TRIPLE_WITH_SINGLE, 0),
        ("333D", PatternKind.TRIPLE_WITH_SINGLE, 0),
        ("222X", PatternKind.TRIPLE_WITH_SINGLE, 12),
        ("222D", PatternKind.TRIPLE_WITH_SINGLE, 12),
        ("33344", PatternKind.TRIPLE_WITH_PAIR, 0),
        ("33444", PatternKind.TRIPLE_WITH_PAIR, 1),
        ("33322", PatternKind.TRIPLE_WITH_PAIR, 0),
        ("AA222", PatternKind.TRIPLE_WITH_PAIR, 12),
    ],
    ids=[
        "single",
        "lower-single",
        "two",
        "small-joker",
        "big-joker",
        "two-small",
        "two-big",
        "pair",
        "lower-pair",
        "pair-twos",
        "triple-twos",
    ],
)
def test_triple_with_single_or_ordinary_pair(
    text: str, kind: PatternKind, main_rank: int
) -> None:
    cards = parse(text)
    assert _classify_triple_with_ordinary_kicker(cards) == Move(
        kind, main_rank, 1, cards
    )
    assert classify(cards, RulesConfig()) == Move(kind, main_rank, 1, cards)


@pytest.mark.parametrize("text", ["33", "333", "3333", "333444", "33345", "34567"])
def test_ordinary_triple_step_requires_exact_shape(text: str) -> None:
    assert _classify_triple_with_ordinary_kicker(parse(text)) is None


def test_move_preserves_cards_and_is_immutable() -> None:
    cards = parse("7333")
    move = Move(PatternKind.TRIPLE_WITH_SINGLE, int(Rank.THREE), 1, cards)
    assert move.cards is cards
    assert move.text == "3337"
    with pytest.raises(FrozenInstanceError):
        move.length = 2


def test_move_text_reuses_count_vector_validation() -> None:
    move = Move(PatternKind.SINGLE, 0, 1, (5,) + (0,) * 14)
    with pytest.raises(ValueError):
        _ = move.text


def _plane(text: str, kind: PatternKind, main_rank: int, length: int) -> Move:
    # 来自不同输入的合法候选，隔离验证选择策略的各层优先级。
    return Move(kind, main_rank, length, parse(text))


@pytest.mark.parametrize(
    "candidates, expected",
    [
        (
            (
                _plane("33344456", PatternKind.PLANE_WITH_SINGLES, 1, 2),
                _plane("5556667788", PatternKind.PLANE_WITH_PAIRS, 3, 2),
            ),
            _plane("33344456", PatternKind.PLANE_WITH_SINGLES, 1, 2),
        ),
        (
            (
                _plane("333444", PatternKind.PLANE, 1, 2),
                _plane("333444555678", PatternKind.PLANE_WITH_SINGLES, 2, 3),
            ),
            _plane("333444", PatternKind.PLANE, 1, 2),
        ),
        (
            (
                _plane("333444555678", PatternKind.PLANE_WITH_SINGLES, 2, 3),
                _plane("55566678", PatternKind.PLANE_WITH_SINGLES, 3, 2),
            ),
            _plane("333444555678", PatternKind.PLANE_WITH_SINGLES, 2, 3),
        ),
        (
            (
                _plane("33344456", PatternKind.PLANE_WITH_SINGLES, 1, 2),
                _plane("44455567", PatternKind.PLANE_WITH_SINGLES, 2, 2),
            ),
            _plane("44455567", PatternKind.PLANE_WITH_SINGLES, 2, 2),
        ),
    ],
    ids=[
        "singles-before-pairs",
        "bare-before-singles",
        "length-before-rank",
        "higher-rank",
    ],
)
def test_plane_candidate_selection_follows_q004(candidates, expected: Move) -> None:
    for ordering in permutations(candidates):
        assert _preferred_plane(ordering) == expected


def test_no_plane_candidates_has_no_preferred_move() -> None:
    assert _preferred_plane(()) is None


@given(st.permutations(tuple("333444555666")))
def test_q004_bare_plane_is_order_independent(symbols: list[str]) -> None:
    cards = parse("".join(symbols))
    expected = Move(PatternKind.PLANE, int(Rank.SIX), 4, cards)
    assert _classify_plain(cards) == expected
    assert expected.text == "333444555666"
