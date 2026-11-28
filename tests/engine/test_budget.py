from dataclasses import dataclass

import pytest
from hypothesis import given
from hypothesis import strategies as st

from pkddz.engine.budget import (
    BudgetClock,
    BudgetClockError,
    BudgetError,
    BudgetExhaustedError,
    CallKind,
    CallOutcome,
    CallStatus,
    OffTurnQueries,
    TurnBudget,
    remaining_budget,
    sample_clock,
    start_clock,
)
from pkddz.engine.events import Budget


@dataclass
class FakeClock:
    """测试专用可控时钟；可变读数用于确定性推进时间。"""

    now_ms: int = 0

    def __call__(self) -> int:
        """返回当前测试读数。"""
        return self.now_ms


@pytest.mark.parametrize("elapsed", [0, 1, 119999, 120000, 120001])
def test_remaining_time_boundary(elapsed):
    initial = Budget(time_left_ms=120000, queries_left=16, submits_left=2)
    result = remaining_budget(initial, elapsed)
    assert result.time_left_ms == max(0, 120000 - elapsed)
    assert result.queries_left == 16
    assert result.submits_left == 2
    assert initial.time_left_ms == 120000
    assert set(result.model_dump()) == {"time_left_ms", "queries_left", "submits_left"}


def test_repeated_samples_and_independent_games():
    clock = FakeClock(1000)
    first = start_clock(clock)
    second = start_clock(clock, elapsed_ms=20)
    clock.now_ms += 40
    sampled = sample_clock(first, clock)
    assert sampled.elapsed_ms == 40
    assert sample_clock(sampled, clock) == sampled
    assert first.elapsed_ms == 0
    assert second.elapsed_ms == 20
    clock.now_ms += 2
    assert sample_clock(sampled, clock).elapsed_ms == 42


def test_restore_uses_new_monotonic_origin():
    clock = FakeClock(500000)
    restored = start_clock(clock, elapsed_ms=700)
    clock.now_ms += 10
    assert sample_clock(restored, clock).elapsed_ms == 710


@pytest.mark.parametrize("invalid", [-1, True, 1.5, float("inf"), "1"])
def test_invalid_time_is_rejected(invalid):
    with pytest.raises(BudgetClockError):
        BudgetClock(sampled_ms=invalid)
    with pytest.raises(BudgetClockError):
        BudgetClock(sampled_ms=0, elapsed_ms=invalid)
    with pytest.raises(BudgetClockError):
        remaining_budget(
            Budget(time_left_ms=10, queries_left=1, submits_left=1), invalid
        )


def test_backwards_clock_rejected_without_mutation():
    clock = FakeClock(100)
    state = start_clock(clock)
    clock.now_ms = 99
    with pytest.raises(BudgetClockError):
        sample_clock(state, clock)
    assert state == BudgetClock(sampled_ms=100)


@given(st.lists(st.integers(min_value=0, max_value=100000), max_size=50))
def test_elapsed_conserved_without_duplicate_deductions(increments):
    clock = FakeClock()
    state = start_clock(clock)
    for increment in increments:
        clock.now_ms += increment
        state = sample_clock(state, clock)
    assert state.elapsed_ms == sum(increments)
    initial = Budget(time_left_ms=120000, queries_left=3, submits_left=1)
    snapshot = remaining_budget(initial, state.elapsed_ms)
    assert snapshot.time_left_ms + min(state.elapsed_ms, 120000) == 120000
    assert sample_clock(state, clock) == state


@pytest.mark.parametrize("kind,limit", [(CallKind.QUERY, 16), (CallKind.SUBMIT, 2)])
def test_separate_call_limits_and_player_failure(kind, limit):
    budget = TurnBudget(FakeClock())
    for index in range(limit):
        identifier = str(index)
        reservation = budget.reserve(identifier, kind)
        assert budget.reserve(identifier, kind) == reservation
        result = budget.commit(
            identifier, CallOutcome.PLAYER_FAILURE, reason="invalid player input"
        )
        assert (
            budget.commit(
                identifier, CallOutcome.PLAYER_FAILURE, reason="invalid player input"
            )
            == result
        )
    with pytest.raises(BudgetExhaustedError):
        budget.reserve("overflow", kind)
    snapshot = budget.snapshot()
    assert snapshot.queries_left + snapshot.submits_left == 18 - limit


def test_query_exhaustion_does_not_block_submission():
    budget = TurnBudget(
        FakeClock(), Budget(time_left_ms=10, queries_left=0, submits_left=1)
    )
    budget.reserve("submit", CallKind.SUBMIT)
    budget.commit("submit", CallOutcome.SUCCESS, reason="accepted")
    assert budget.snapshot() == Budget(time_left_ms=10, queries_left=0, submits_left=0)


@pytest.mark.parametrize("elapsed", [119999, 120000, 120001])
def test_reserve_deadline(elapsed):
    clock = FakeClock()
    budget = TurnBudget(clock)
    clock.now_ms = elapsed
    if elapsed >= 120000:
        with pytest.raises(BudgetExhaustedError):
            budget.reserve("call", CallKind.QUERY)
    else:
        budget.reserve("call", CallKind.QUERY)
    assert budget.snapshot().time_left_ms == max(0, 120000 - elapsed)


def test_platform_failure_rolls_back_time_count_and_backoff():
    clock = FakeClock()
    budget = TurnBudget(clock)
    clock.now_ms = 7
    budget.reserve("platform", CallKind.QUERY)
    clock.now_ms = 507
    budget.suspend()
    frozen = budget.snapshot()
    clock.now_ms += 900000
    budget.suspend()
    assert budget.snapshot() == frozen
    with pytest.raises(BudgetError):
        budget.reserve("blocked", CallKind.QUERY)
    with pytest.raises(BudgetError):
        budget.commit("platform", reason="unknown")
    assert budget.snapshot() == frozen
    result = budget.rollback("platform", reason="429")
    assert result.status == CallStatus.ROLLED_BACK
    assert budget.rollback("platform", reason="429") == result
    assert budget.snapshot() == Budget(
        time_left_ms=119993, queries_left=16, submits_left=2
    )
    budget.resume()
    budget.resume()
    clock.now_ms += 3
    assert budget.snapshot().time_left_ms == 119990
    assert budget.reserve("platform", CallKind.QUERY) == result
    with pytest.raises(BudgetError):
        budget.commit("platform", reason="retry cannot rewrite final settlement")


def test_unknown_failure_is_charged_and_audited():
    budget = TurnBudget(FakeClock())
    budget.reserve("unknown", CallKind.QUERY)
    result = budget.commit("unknown", reason="unclassified failure")
    assert result.outcome == CallOutcome.UNKNOWN
    assert result.reason == "unclassified failure"
    assert budget.snapshot().queries_left == 15
    with pytest.raises(BudgetError):
        budget.rollback("unknown", reason="arbitrary compensation")
    with pytest.raises(BudgetError):
        budget.commit("unknown", reason="rewrite")


def test_non_turn_quota_is_per_game_player_and_independent():
    first = OffTurnQueries()
    second = OffTurnQueries()
    turn = TurnBudget(FakeClock())
    first.reserve("platform")
    first.rollback("platform", reason="network")
    for index in range(10):
        first.reserve(str(index))
        first.commit(str(index), reason="unknown failure")
    with pytest.raises(BudgetExhaustedError):
        first.reserve("overflow")
    assert first.remaining() == 0
    assert second.remaining() == 10
    assert turn.snapshot().queries_left == 16


def test_pending_serialization_and_invalid_settlement():
    budget = TurnBudget(FakeClock())
    budget.reserve("one", CallKind.QUERY)
    with pytest.raises(BudgetError):
        budget.reserve("two", CallKind.QUERY)
    with pytest.raises(BudgetError):
        budget.reserve("one", CallKind.SUBMIT)
    with pytest.raises(BudgetError):
        budget.commit("missing", reason="missing")
    with pytest.raises(BudgetError):
        budget.rollback("missing", reason="missing")
    with pytest.raises(BudgetError):
        budget.commit("one", reason="")
    with pytest.raises(BudgetError):
        budget.rollback("one", reason="")
    assert budget.snapshot().queries_left == 15


@given(st.lists(st.booleans(), max_size=16))
def test_reservations_conserve_query_balance(platform_failures):
    budget = TurnBudget(FakeClock())
    for index, is_platform_failure in enumerate(platform_failures):
        _settle_example(budget, str(index), is_platform_failure=is_platform_failure)
    charged = platform_failures.count(False)
    assert budget.snapshot().queries_left + charged == 16
    assert budget.snapshot().submits_left == 2


def _settle_example(budget, identifier, *, is_platform_failure):
    budget.reserve(identifier, CallKind.QUERY)
    if is_platform_failure:
        budget.rollback(identifier, reason="platform")
        budget.rollback(identifier, reason="platform")
    else:
        budget.commit(identifier, CallOutcome.SUCCESS, reason="ok")
        budget.commit(identifier, CallOutcome.SUCCESS, reason="ok")


@pytest.mark.parametrize("identifier", ["", None, 4, False])
def test_bad_call_id_preserves_balance(identifier):
    budget = TurnBudget(FakeClock())
    before = budget.snapshot()
    with pytest.raises(BudgetError):
        budget.reserve(identifier, CallKind.QUERY)
    assert budget.snapshot() == before


@pytest.mark.parametrize("kind", ["query", None, 4])
def test_bad_call_kind_preserves_balance(kind):
    budget = TurnBudget(FakeClock())
    before = budget.snapshot()
    with pytest.raises(BudgetError):
        budget.reserve("bad", kind)
    assert budget.snapshot() == before


def test_bad_outcome_or_reason_preserves_pending_reservation():
    budget = TurnBudget(FakeClock())
    budget.reserve("pending", CallKind.QUERY)
    before = budget.snapshot()
    with pytest.raises(BudgetError):
        budget.commit("pending", "success", reason="invalid type")
    with pytest.raises(BudgetError):
        budget.commit("pending", reason=None)
    with pytest.raises(BudgetError):
        budget.rollback("pending", reason=None)
    assert budget.snapshot() == before
    budget.commit("pending", reason="unclassified failure")


def test_backwards_resume_keeps_account_suspended():
    clock = FakeClock(10)
    budget = TurnBudget(clock)
    clock.now_ms = 20
    budget.suspend()
    before = budget.snapshot()
    clock.now_ms = 19
    with pytest.raises(BudgetClockError):
        budget.resume()
    assert budget.snapshot() == before
    with pytest.raises(BudgetError):
        budget.reserve("still suspended", CallKind.QUERY)
    clock.now_ms = 100
    budget.resume()
    assert budget.snapshot() == before


def test_platform_failure_can_refund_beyond_deadline_without_forfeit():
    clock = FakeClock()
    budget = TurnBudget(clock)
    clock.now_ms = 100
    budget.reserve("network", CallKind.SUBMIT)
    clock.now_ms = 500000
    assert budget.snapshot().time_left_ms == 0
    budget.suspend()
    budget.rollback("network", reason="network failure")
    assert budget.snapshot() == Budget(
        time_left_ms=119900, queries_left=16, submits_left=2
    )
    with pytest.raises(BudgetError):
        budget.rollback("network", reason="rewrite reason")


@given(
    st.integers(min_value=0, max_value=1000),
    st.integers(min_value=0, max_value=1000000),
    st.integers(min_value=0, max_value=1000),
)
def test_cross_call_time_refund_conserves_player_time(before, provider, after):
    clock = FakeClock()
    budget = TurnBudget(clock)
    clock.now_ms += before
    budget.reserve("provider", CallKind.QUERY)
    clock.now_ms += provider
    budget.rollback("provider", reason="platform")
    clock.now_ms += after
    snapshot = budget.snapshot()
    budget.rollback("provider", reason="platform")
    assert budget.snapshot() == snapshot
    assert snapshot.time_left_ms + before + after == 120000
    assert snapshot.queries_left == 16


def test_two_submits_and_sixteen_queries_have_no_hidden_extra_category():
    budget = TurnBudget(FakeClock())
    _consume_kind(budget, CallKind.QUERY, 16)
    _consume_kind(budget, CallKind.SUBMIT, 2)
    assert budget.snapshot().queries_left == budget.snapshot().submits_left == 0
    assert budget.snapshot().time_left_ms == 120000


def _consume_kind(budget, kind, count):
    for index in range(count):
        identifier = f"{kind}:{index}"
        budget.reserve(identifier, kind)
        budget.commit(identifier, CallOutcome.SUCCESS, reason="ok")
