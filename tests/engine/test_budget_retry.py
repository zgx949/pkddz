"""e286 授权的逻辑请求与内部实际尝试分离回归。"""

import pytest

from pkddz.engine.budget import (
    BudgetError,
    CallKind,
    CallOutcome,
    CallStatus,
    OffTurnQueries,
    TurnBudget,
)
from pkddz.engine.events import Budget


class FakeClock:
    """测试可变时钟，不使用真实时间。"""

    def __init__(self):
        """从零开始每次独立测试。"""
        self.now_ms = 0

    def __call__(self):
        """返回假时钟毫秒。"""
        return self.now_ms


def test_retry_new_attempt_success_charged_once_and_replayed():
    clock = FakeClock()
    budget = TurnBudget(clock)
    budget.reserve("attempt1", CallKind.QUERY, request_id="logical")
    clock.now_ms = 500
    budget.suspend()
    budget.rollback("attempt1", reason="429")
    clock.now_ms = 500000
    budget.resume()
    budget.reserve("attempt2", CallKind.QUERY, request_id="logical")
    clock.now_ms += 30
    completed = budget.commit("attempt2", CallOutcome.SUCCESS, reason="ok")
    expected = Budget(time_left_ms=119970, queries_left=15, submits_left=2)
    assert budget.snapshot() == expected
    assert budget.reserve("attempt2", CallKind.QUERY, request_id="logical") == completed
    assert budget.reserve("attempt3", CallKind.QUERY, request_id="logical") == completed
    assert budget.reserve("attempt3", CallKind.QUERY, request_id="logical") == completed
    assert budget.commit("attempt3", CallOutcome.SUCCESS, reason="ok") == completed
    assert budget.snapshot() == expected
    with pytest.raises(BudgetError):
        budget.rollback("attempt3", reason="cannot refund replay")
    with pytest.raises(BudgetError):
        budget.commit("attempt1", CallOutcome.SUCCESS, reason="cannot reopen")


def test_identity_conflicts_and_pending_attempt_cannot_bypass_quota():
    budget = TurnBudget(FakeClock())
    budget.reserve("attempt", CallKind.SUBMIT, request_id="logical")
    with pytest.raises(BudgetError):
        budget.reserve("attempt", CallKind.SUBMIT, request_id="other")
    with pytest.raises(BudgetError):
        budget.reserve("attempt2", CallKind.SUBMIT, request_id="logical")
    with pytest.raises(BudgetError):
        budget.reserve("attempt", CallKind.QUERY, request_id="logical")
    budget.commit("attempt", CallOutcome.SUCCESS, reason="ok")
    with pytest.raises(BudgetError):
        budget.reserve("attempt2", CallKind.QUERY, request_id="logical")
    budget.reserve("alias", CallKind.SUBMIT, request_id="logical")
    with pytest.raises(BudgetError):
        budget.reserve("alias", CallKind.SUBMIT, request_id="other")
    assert budget.snapshot().submits_left == 1


def test_rollback_only_refunds_its_attempt_not_prior_success():
    clock = FakeClock()
    budget = TurnBudget(clock)
    budget.reserve("success", CallKind.QUERY)
    clock.now_ms = 25
    budget.commit("success", CallOutcome.SUCCESS, reason="ok")
    clock.now_ms = 30
    budget.reserve("failed", CallKind.QUERY, request_id="retryable")
    clock.now_ms = 10000
    budget.rollback("failed", reason="network")
    assert budget.snapshot() == Budget(
        time_left_ms=119970, queries_left=15, submits_left=2
    )
    clock.now_ms += 10
    budget.rollback("failed", reason="network")
    assert budget.snapshot().time_left_ms == 119960
    budget.reserve("retry", CallKind.QUERY, request_id="retryable")
    budget.commit("retry", reason="unknown failure")
    assert budget.snapshot().queries_left == 14


def test_retry_exhaustion_remains_suspended_without_player_charge():
    clock = FakeClock()
    budget = TurnBudget(clock)
    for index in range(5):
        _platform_attempt(budget, clock, str(index))
    expected = Budget(time_left_ms=120000, queries_left=16, submits_left=2)
    assert budget.snapshot() == expected
    clock.now_ms += 1000000
    assert budget.snapshot() == expected
    with pytest.raises(BudgetError):
        budget.reserve("no more retries", CallKind.QUERY)
    with pytest.raises(BudgetError):
        budget.commit("4", reason="suspended")


def _platform_attempt(budget, clock, identifier):
    budget.resume()
    reservation = budget.reserve(identifier, CallKind.QUERY, request_id="logical")
    assert reservation.status == CallStatus.RESERVED
    clock.now_ms += 200
    budget.suspend()
    budget.rollback(identifier, reason="provider unavailable")
    clock.now_ms += 2000


@pytest.mark.parametrize("request_id", ["", False, 5])
def test_invalid_logical_request_id_rejected(request_id):
    budget = TurnBudget(FakeClock())
    with pytest.raises(BudgetError):
        budget.reserve("attempt", CallKind.QUERY, request_id=request_id)
    assert budget.snapshot().queries_left == 16


def test_off_turn_platform_retry_then_success_once():
    budget = OffTurnQueries()
    budget.reserve("one", request_id="logical")
    budget.rollback("one", reason="network")
    budget.reserve("two", request_id="logical")
    result = budget.commit("two", CallOutcome.SUCCESS, reason="ok")
    assert budget.reserve("three", request_id="logical") == result
    budget.commit("three", CallOutcome.SUCCESS, reason="ok")
    assert budget.remaining() == 9


def test_rolled_back_logical_request_cannot_change_kind():
    budget = TurnBudget(FakeClock())
    budget.reserve("first", CallKind.QUERY, request_id="logical")
    budget.rollback("first", reason="platform")
    with pytest.raises(BudgetError):
        budget.reserve("second", CallKind.SUBMIT, request_id="logical")
    assert budget.snapshot().queries_left == 16
    assert budget.snapshot().submits_left == 2
