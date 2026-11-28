"""T20 F2 最小 T11 扩展：实时、有限区间、幂等退款且不增加工具配额。"""

import pytest

from pkddz.engine import Budget, BudgetError, CallKind, TurnBudget


class Clock:
    """测试可变原始单调时钟。"""

    def __init__(self):
        """所有测试从零开始。"""
        self.now = 0

    def __call__(self):
        """返回原始毫秒，不裁剪已超时区间。"""
        return self.now


@pytest.mark.parametrize("elapsed", [60000, 120000, 120001, 500000])
@pytest.mark.parametrize("platform_failure", [False, True])
def test_interval_snapshot_is_live_and_only_platform_failure_refunded(
    elapsed, platform_failure
):
    clock = Clock()
    budget = TurnBudget(clock)
    budget.begin_timing("attempt")
    clock.now = elapsed
    observed = budget.snapshot()
    assert observed == Budget(
        time_left_ms=max(0, 120000 - elapsed), queries_left=16, submits_left=2
    )
    budget.finish_timing("attempt", platform_failure=platform_failure)
    expected = max(0, 120000 - elapsed)
    if platform_failure:
        expected = 120000
    assert budget.snapshot().time_left_ms == expected
    assert clock.now == elapsed


def test_refund_retains_prior_success_idle_time_and_never_rewinds_raw_clock():
    clock = Clock()
    budget = TurnBudget(clock)
    budget.reserve("query", CallKind.QUERY)
    clock.now = 50
    budget.commit("query", reason="earlier completed query")
    clock.now = 70
    budget.begin_timing("provider1")
    clock.now = 100070
    assert budget.snapshot().time_left_ms == 19930
    budget.finish_timing("provider1", platform_failure=True)
    assert budget.snapshot().time_left_ms == 119930
    clock.now += 17
    budget.finish_timing("provider1", platform_failure=True)
    assert budget.snapshot().time_left_ms == 119913
    budget.begin_timing("provider2")
    clock.now += 11
    budget.finish_timing("provider2", platform_failure=False)
    assert budget.snapshot() == Budget(
        time_left_ms=119902, queries_left=15, submits_left=2
    )


def test_pending_interval_cannot_overlap_calls_or_other_interval():
    budget = TurnBudget(Clock())
    budget.reserve("query", CallKind.QUERY)
    with pytest.raises(BudgetError):
        budget.begin_timing("provider")
    budget.commit("query", reason="settled before generation")
    budget.begin_timing("provider")
    budget.begin_timing("provider")
    with pytest.raises(BudgetError):
        budget.begin_timing("other-provider")
    with pytest.raises(BudgetError):
        budget.reserve("submit", CallKind.SUBMIT)
    budget.finish_timing("provider", platform_failure=False)
    budget.reserve("submit", CallKind.SUBMIT)
    budget.commit("submit", reason="no interval left pending")


def test_paused_interval_refunds_only_running_time_and_resume_stays_monotonic():
    clock = Clock()
    budget = TurnBudget(clock)
    clock.now = 15
    budget.begin_timing("provider")
    clock.now = 35
    budget.suspend()
    clock.now = 900000
    assert budget.snapshot().time_left_ms == 119965
    with pytest.raises(BudgetError):
        budget.finish_timing("provider", platform_failure=False)
    budget.finish_timing("provider", platform_failure=True)
    assert budget.snapshot().time_left_ms == 119985
    with pytest.raises(BudgetError):
        budget.begin_timing("while-paused")
    budget.resume()
    clock.now += 5
    assert budget.snapshot().time_left_ms == 119980


def test_interval_terminal_is_mutually_exclusive_and_never_reopened():
    clock = Clock()
    budget = TurnBudget(clock)
    budget.begin_timing("provider")
    clock.now = 40
    budget.finish_timing("provider", platform_failure=False)
    budget.begin_timing("provider")
    clock.now += 3
    budget.finish_timing("provider", platform_failure=False)
    assert budget.snapshot().time_left_ms == 119957
    with pytest.raises(BudgetError):
        budget.finish_timing("provider", platform_failure=True)
    with pytest.raises(BudgetError):
        budget.finish_timing("unknown", platform_failure=True)


@pytest.mark.parametrize("identifier", ["", False, 7])
def test_invalid_interval_identity_rejected(identifier):
    budget = TurnBudget(Clock())
    with pytest.raises(BudgetError):
        budget.begin_timing(identifier)
    assert budget.snapshot().queries_left == 16
