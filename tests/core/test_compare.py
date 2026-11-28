"""通过合法识别的 Move 验证 FR-RULE-02 的公开压制关系。"""

from itertools import permutations

import pytest

from pkddz.core import Move, PatternKind, RulesConfig, can_beat, classify, parse

ORDINARY_CASES = (
    (PatternKind.SINGLE, "3", "4"),
    (PatternKind.PAIR, "33", "44"),
    (PatternKind.TRIPLE, "333", "444"),
    (PatternKind.TRIPLE_WITH_SINGLE, "333D", "3444"),
    (PatternKind.TRIPLE_WITH_PAIR, "33322", "33444"),
    (PatternKind.STRAIGHT, "34567", "45678"),
    (PatternKind.PAIR_STRAIGHT, "334455", "445566"),
    (PatternKind.PLANE, "333444", "444555"),
    (PatternKind.PLANE_WITH_SINGLES, "333444XD", "33444555"),
    (PatternKind.PLANE_WITH_PAIRS, "333444AA22", "3344455566"),
    (PatternKind.FOUR_WITH_TWO_SINGLES, "3333XD", "334444"),
    (PatternKind.FOUR_WITH_TWO_PAIRS, "3333AA22", "33444455"),
)
SAME_KIND_CASES = (*ORDINARY_CASES, (PatternKind.BOMB, "3333", "4444"))


def _move(text: str) -> Move:
    move = classify(parse(text), RulesConfig())
    assert move is not None, text
    assert move.kind != PatternKind.PASS
    return move


@pytest.mark.parametrize(
    "case", SAME_KIND_CASES, ids=[case[0].value for case in SAME_KIND_CASES]
)
@pytest.mark.parametrize(
    "move_index, prev_index, expected",
    [
        pytest.param(1, 0, True, id="higher-main"),
        pytest.param(0, 1, False, id="lower-main"),
        pytest.param(0, 0, False, id="equal-lower-main"),
        pytest.param(1, 1, False, id="equal-higher-main"),
    ],
)
def test_same_kind_requires_strictly_higher_main(
    case: tuple[PatternKind, str, str],
    move_index: int,
    prev_index: int,
    *,
    expected: bool,
) -> None:
    kind, lower_text, higher_text = case
    moves = (_move(lower_text), _move(higher_text))
    assert all(move.kind == kind for move in moves)
    assert can_beat(moves[move_index], moves[prev_index]) is expected


def _different_kind_cases() -> list:
    return [
        pytest.param(move, prev, id=f"{move[0].value}-over-{prev[0].value}")
        for move, prev in permutations(ORDINARY_CASES, 2)
    ]


@pytest.mark.parametrize("move_case, prev_case", _different_kind_cases())
def test_different_ordinary_kinds_cannot_beat_each_other(
    move_case: tuple[PatternKind, str, str],
    prev_case: tuple[PatternKind, str, str],
) -> None:
    move = _move(move_case[2])
    prev = _move(prev_case[1])
    assert move.kind == move_case[0]
    assert prev.kind == prev_case[0]
    assert can_beat(move, prev) is False


@pytest.mark.parametrize(
    "kind, shorter_text, longer_text",
    [
        pytest.param(PatternKind.STRAIGHT, "34567", "456789", id="straight"),
        pytest.param(
            PatternKind.PAIR_STRAIGHT, "334455", "44556677", id="pair-straight"
        ),
        pytest.param(PatternKind.PLANE, "333444", "444555666", id="plane"),
        pytest.param(
            PatternKind.PLANE_WITH_SINGLES,
            "33344478",
            "444555666789",
            id="plane-with-singles",
        ),
        pytest.param(
            PatternKind.PLANE_WITH_PAIRS,
            "3334447788",
            "444555666778899",
            id="plane-with-pairs",
        ),
        pytest.param(PatternKind.STRAIGHT, "45678", "345678", id="straight-same-main"),
        pytest.param(
            PatternKind.PAIR_STRAIGHT,
            "445566",
            "33445566",
            id="pair-straight-same-main",
        ),
        pytest.param(PatternKind.PLANE, "444555", "333444555", id="plane-same-main"),
        pytest.param(
            PatternKind.PLANE_WITH_SINGLES,
            "44455589",
            "333444555678",
            id="plane-with-singles-same-main",
        ),
        pytest.param(
            PatternKind.PLANE_WITH_PAIRS,
            "4445558899",
            "333444555667788",
            id="plane-with-pairs-same-main",
        ),
    ],
)
def test_different_run_lengths_cannot_beat_in_either_direction(
    kind: PatternKind, shorter_text: str, longer_text: str
) -> None:
    shorter = _move(shorter_text)
    longer = _move(longer_text)
    assert shorter.kind == longer.kind == kind
    assert shorter.length < longer.length
    assert can_beat(shorter, longer) is False
    assert can_beat(longer, shorter) is False


@pytest.mark.parametrize(
    "kind, lower_text, higher_text, equal_text",
    [
        pytest.param(
            PatternKind.TRIPLE_WITH_SINGLE, "333D", "3444", "444D", id="triple-single"
        ),
        pytest.param(
            PatternKind.TRIPLE_WITH_PAIR, "33322", "33444", "44422", id="triple-pair"
        ),
        pytest.param(
            PatternKind.PLANE_WITH_SINGLES,
            "333444XD",
            "33444555",
            "444555XD",
            id="plane-singles",
        ),
        pytest.param(
            PatternKind.PLANE_WITH_PAIRS,
            "333444AA22",
            "3344455566",
            "444555AA22",
            id="plane-pairs",
        ),
        pytest.param(
            PatternKind.FOUR_WITH_TWO_SINGLES,
            "3333XD",
            "334444",
            "4444XD",
            id="four-singles",
        ),
        pytest.param(
            PatternKind.FOUR_WITH_TWO_PAIRS,
            "3333AA22",
            "33444455",
            "4444AA22",
            id="four-pairs",
        ),
    ],
)
def test_kickers_do_not_change_main_comparison_or_break_ties(
    kind: PatternKind, lower_text: str, higher_text: str, equal_text: str
) -> None:
    lower = _move(lower_text)
    higher = _move(higher_text)
    equal = _move(equal_text)
    assert lower.kind == higher.kind == equal.kind == kind
    assert can_beat(higher, lower) is True
    assert can_beat(lower, higher) is False
    assert can_beat(higher, equal) is False
    assert can_beat(equal, higher) is False


@pytest.mark.parametrize(
    "case", ORDINARY_CASES, ids=[case[0].value for case in ORDINARY_CASES]
)
@pytest.mark.parametrize(
    "special_text", ["3333", "2222", "XD"], ids=["bomb-3", "bomb-2", "rocket"]
)
def test_every_ordinary_kind_loses_to_bombs_and_rocket_in_both_directions(
    case: tuple[PatternKind, str, str], special_text: str
) -> None:
    ordinary = _move(case[2])
    special = _move(special_text)
    assert ordinary.kind == case[0]
    assert can_beat(special, ordinary) is True
    assert can_beat(ordinary, special) is False


@pytest.mark.parametrize(
    "move_text, prev_text, expected",
    [
        pytest.param("3333", "3333", False, id="small-bomb-self"),
        pytest.param("3333", "2222", False, id="small-bomb-over-big-bomb"),
        pytest.param("3333", "XD", False, id="small-bomb-over-rocket"),
        pytest.param("2222", "3333", True, id="big-bomb-over-small-bomb"),
        pytest.param("2222", "2222", False, id="big-bomb-self"),
        pytest.param("2222", "XD", False, id="big-bomb-over-rocket"),
        pytest.param("XD", "3333", True, id="rocket-over-small-bomb"),
        pytest.param("XD", "2222", True, id="rocket-over-big-bomb"),
        pytest.param("XD", "XD", False, id="rocket-self"),
    ],
)
def test_bomb_and_rocket_relation_matrix(
    move_text: str, prev_text: str, *, expected: bool
) -> None:
    assert can_beat(_move(move_text), _move(prev_text)) is expected
