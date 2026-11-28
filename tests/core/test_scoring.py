"""验证 Q-006 的正式/表演计分契约、零和性质与输入边界。"""

from dataclasses import FrozenInstanceError, replace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from pkddz.core.scoring import (
    ShowFactors,
    Side,
    official_scores,
    show_multiplier,
    show_scores,
)

NO_FACTORS = ShowFactors(0, 0, spring=False, anti_spring=False)
BOMB = replace(NO_FACTORS, bombs=1)
ROCKET = replace(NO_FACTORS, rockets=1)
SPRING = replace(NO_FACTORS, spring=True)
ANTI_SPRING = replace(NO_FACTORS, anti_spring=True)
MIXED = replace(NO_FACTORS, bombs=2, rockets=1)
OFFICIAL = {Side.LANDLORD: (2, -1, -1), Side.FARMERS: (-2, 1, 1)}


@pytest.mark.parametrize(
    "winner_side, landlord_seat, expected",
    [
        pytest.param(Side.LANDLORD, 0, (2, -1, -1), id="landlord-seat0-wins"),
        pytest.param(Side.LANDLORD, 1, (-1, 2, -1), id="landlord-seat1-wins"),
        pytest.param(Side.LANDLORD, 2, (-1, -1, 2), id="landlord-seat2-wins"),
        pytest.param(Side.FARMERS, 0, (-2, 1, 1), id="farmers-seat0-landlord"),
        pytest.param(Side.FARMERS, 1, (1, -2, 1), id="farmers-seat1-landlord"),
        pytest.param(Side.FARMERS, 2, (1, 1, -2), id="farmers-seat2-landlord"),
    ],
)
def test_official_scores_follow_side_and_landlord_seat(
    winner_side: Side, landlord_seat: int, expected: tuple[int, int, int]
) -> None:
    scores = official_scores(winner_side, landlord_seat)
    assert scores == expected
    assert isinstance(scores, tuple)
    assert sum(scores) == 0


@pytest.mark.parametrize(
    "factors, expected",
    [
        pytest.param(NO_FACTORS, 1, id="no-doubling"),
        pytest.param(BOMB, 2, id="one-bomb"),
        pytest.param(ROCKET, 2, id="one-rocket"),
        pytest.param(SPRING, 2, id="spring"),
        pytest.param(ANTI_SPRING, 2, id="anti-spring"),
        pytest.param(replace(NO_FACTORS, bombs=2), 4, id="two-bombs"),
        pytest.param(MIXED, 8, id="two-bombs-one-rocket"),
        pytest.param(replace(MIXED, spring=True), 16, id="mixed-spring"),
        pytest.param(replace(MIXED, anti_spring=True), 16, id="mixed-anti-spring"),
        pytest.param(replace(NO_FACTORS, bombs=64), 2**64, id="unbounded-integer"),
    ],
)
def test_show_multiplier_counts_every_factor(
    factors: ShowFactors, expected: int
) -> None:
    assert show_multiplier(factors) == expected


@pytest.mark.parametrize(
    "winner_side, base, factors, expected",
    [
        pytest.param(Side.LANDLORD, 1, NO_FACTORS, (2, -1, -1), id="landlord-base1"),
        pytest.param(Side.FARMERS, 1, NO_FACTORS, (-2, 1, 1), id="farmers-base1"),
        pytest.param(Side.LANDLORD, 2, NO_FACTORS, (4, -2, -2), id="landlord-base2"),
        pytest.param(Side.FARMERS, 2, NO_FACTORS, (-4, 2, 2), id="farmers-base2"),
        pytest.param(Side.LANDLORD, 3, NO_FACTORS, (6, -3, -3), id="landlord-base3"),
        pytest.param(Side.FARMERS, 3, NO_FACTORS, (-6, 3, 3), id="farmers-base3"),
        pytest.param(Side.LANDLORD, 2, BOMB, (8, -4, -4), id="landlord-bomb"),
        pytest.param(Side.FARMERS, 2, BOMB, (-8, 4, 4), id="farmers-bomb"),
        pytest.param(Side.LANDLORD, 3, ROCKET, (12, -6, -6), id="landlord-rocket"),
        pytest.param(Side.FARMERS, 3, ROCKET, (-12, 6, 6), id="farmers-rocket"),
        pytest.param(Side.LANDLORD, 1, SPRING, (4, -2, -2), id="landlord-spring"),
        pytest.param(
            Side.FARMERS, 1, ANTI_SPRING, (-4, 2, 2), id="farmers-anti-spring"
        ),
        pytest.param(
            Side.LANDLORD, 3, replace(BOMB, bombs=2), (24, -12, -12), id="two-bombs"
        ),
        pytest.param(
            Side.FARMERS, 3, replace(BOMB, bombs=2), (-24, 12, 12), id="farmers-bombs"
        ),
        pytest.param(Side.LANDLORD, 2, MIXED, (32, -16, -16), id="landlord-mixed"),
        pytest.param(Side.FARMERS, 2, MIXED, (-32, 16, 16), id="farmers-mixed"),
        pytest.param(
            Side.LANDLORD,
            3,
            replace(MIXED, spring=True),
            (96, -48, -48),
            id="landlord-mixed-spring",
        ),
        pytest.param(
            Side.FARMERS,
            3,
            replace(MIXED, anti_spring=True),
            (-96, 48, 48),
            id="farmers-mixed-anti-spring",
        ),
    ],
)
def test_show_scores_leave_official_scores_unscaled(
    winner_side: Side,
    base: int,
    factors: ShowFactors,
    expected: tuple[int, int, int],
) -> None:
    scores = show_scores(winner_side, 0, base, factors)
    assert scores == expected
    assert isinstance(scores, tuple)
    assert sum(scores) == 0
    assert official_scores(winner_side, 0) == OFFICIAL[winner_side]


@pytest.mark.parametrize(
    "winner_side, landlord_seat, expected",
    [
        pytest.param(Side.LANDLORD, 1, (-24, 48, -24), id="landlord-seat1"),
        pytest.param(Side.LANDLORD, 2, (-24, -24, 48), id="landlord-seat2"),
        pytest.param(Side.FARMERS, 1, (24, -48, 24), id="farmers-landlord-seat1"),
        pytest.param(Side.FARMERS, 2, (24, 24, -48), id="farmers-landlord-seat2"),
    ],
)
def test_show_scores_rotate_with_landlord(
    winner_side: Side, landlord_seat: int, expected: tuple[int, int, int]
) -> None:
    assert show_scores(winner_side, landlord_seat, 3, MIXED) == expected


@pytest.mark.parametrize("landlord_seat", [-1, 3], ids=["negative", "too-large"])
@pytest.mark.parametrize("winner_side", list(Side), ids=[side.value for side in Side])
def test_invalid_landlord_seat_is_rejected(
    winner_side: Side, landlord_seat: int
) -> None:
    with pytest.raises(ValueError):
        official_scores(winner_side, landlord_seat)
    with pytest.raises(ValueError):
        show_scores(winner_side, landlord_seat, 1, NO_FACTORS)


@pytest.mark.parametrize("base", [-1, 0, 4], ids=["negative", "zero", "too-large"])
def test_invalid_show_base_is_rejected(base: int) -> None:
    with pytest.raises(ValueError):
        show_scores(Side.LANDLORD, 0, base, NO_FACTORS)


@pytest.mark.parametrize(
    "factors",
    [
        pytest.param(replace(NO_FACTORS, bombs=-1), id="negative-bombs"),
        pytest.param(replace(NO_FACTORS, rockets=-1), id="negative-rockets"),
        pytest.param(
            replace(NO_FACTORS, bombs=-1, rockets=-1), id="both-counts-negative"
        ),
        pytest.param(replace(SPRING, anti_spring=True), id="conflicting-springs"),
    ],
)
def test_invalid_factors_are_rejected_by_both_show_functions(
    factors: ShowFactors,
) -> None:
    with pytest.raises(ValueError):
        show_multiplier(factors)
    with pytest.raises(ValueError):
        show_scores(Side.LANDLORD, 0, 1, factors)


@pytest.mark.parametrize(
    "winner_side, factors",
    [
        pytest.param(Side.FARMERS, SPRING, id="spring-with-farmers-win"),
        pytest.param(Side.LANDLORD, ANTI_SPRING, id="anti-spring-with-landlord-win"),
    ],
)
def test_spring_requires_the_matching_winning_side(
    winner_side: Side, factors: ShowFactors
) -> None:
    with pytest.raises(ValueError):
        show_scores(winner_side, 0, 1, factors)


def test_factors_are_immutable_and_sides_match_event_values() -> None:
    assert [side.value for side in Side] == ["landlord", "farmers"]
    with pytest.raises(FrozenInstanceError):
        NO_FACTORS.bombs = 1


@pytest.mark.parametrize("factor_name", ["bombs", "rockets"])
@given(
    winner_side=st.sampled_from(list(Side)),
    values=st.tuples(st.integers(0, 2), st.integers(1, 3), st.integers(0, 32)),
    rockets=st.integers(0, 2),
    has_spring=st.booleans(),
)
def test_scores_conserve_points_and_each_extra_factor_doubles_the_payout(
    winner_side: Side,
    values: tuple[int, int, int],
    rockets: int,
    factor_name: str,
    *,
    has_spring: bool,
) -> None:
    landlord_seat, base, bombs = values
    factors = ShowFactors(
        bombs,
        rockets,
        spring=has_spring and winner_side == Side.LANDLORD,
        anti_spring=has_spring and winner_side == Side.FARMERS,
    )
    scores = show_scores(winner_side, landlord_seat, base, factors)
    farmer_seat = (landlord_seat + 1) % 3
    other_farmer_seat = (landlord_seat + 2) % 3
    assert sum(scores) == 0
    assert scores[farmer_seat] == scores[other_farmer_seat]
    assert scores[landlord_seat] == -2 * scores[farmer_seat]
    assert (scores[landlord_seat] > 0) == (winner_side == Side.LANDLORD)
    increased = show_scores(
        winner_side,
        landlord_seat,
        base,
        replace(factors, **{factor_name: getattr(factors, factor_name) + 1}),
    )
    assert increased == tuple(2 * score for score in scores)
