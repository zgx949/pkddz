"""B2 真实 T20 模型/工具/平台暂停、预算未知结算和显式恢复。"""

import asyncio

import pytest
from tests.server.runtime.control_evidence import write_facts
from tests.server.runtime.control_support import (
    BackoffGate,
    ControlHarness,
    response,
    started,
    submit,
)
from tests.server.runtime.control_tool_support import ToolHarness

from pkddz.agents import (
    DriverPolicy,
    PricingError,
    ProviderFailure,
    RetryableProviderError,
    RetryPolicy,
    ToolInvocation,
    UncertainExecutionError,
)
from pkddz.engine import CallKind, CallOutcome, GameBoundaryError, GameStatus, Seat
from pkddz.store import read_llm_calls


async def test_model_cancel_resume_preserves_turn_bridge_history_and_request(tmp_path):
    instance = ControlHarness(tmp_path)
    provider = instance.provider()
    instance.external.add(("game", Seat.FARMER_ONE))
    try:
        task = await started(instance, provider)
        gate = instance.gates[("game", Seat.LANDLORD)]
        agent = instance.agents[("game", Seat.LANDLORD)]
        turn = instance.registry.game("game").turn_runtime()
        bridge, history = gate.bridge, agent.history
        instance.clock.advance(73)
        await instance.controller.suspend("game")
        assert task.cancelled() and gate.owns_suspension()
        snapshot = turn.budget.snapshot()
        instance.clock.advance(900000)
        assert turn.budget.snapshot() == snapshot
        await instance.controller.suspend("game")
        assert event_types(instance).count("TurnSuspended") == 1
        assert_unknown_audit(instance, provider)
        provider.script.append(response(submit(request_id="stable-submit")))
        await instance.controller.resume("game")
        await gate.driver.task
        assert_model_identity(agent, history, gate, bridge)
        assert turn.budget.snapshot().time_left_ms == 119927
        assert provider.requests[0].request_id == provider.requests[1].request_id
        assert provider.requests[0].attempt_id != provider.requests[1].attempt_id
        assert event_types(instance).count("ActionPlayed") == 1
        write_facts(instance, "model-resume-facts", tasks=(task, gate.driver.task))
    finally:
        await instance.close()


def assert_model_identity(agent, history, gate, bridge):
    assert gate.bridge is bridge and gate.owned_runtime is None
    assert agent.history[: len(history)] == history


def event_types(instance):
    return [event["type"] for event in instance.events()]


def assert_unknown_audit(instance, provider):
    calls = read_llm_calls(instance.registry.database.connection, "game")
    assert len(calls) == 1
    assert "CancelledError" in calls[0].error
    assert calls[0].response["accounting"]["complete"] is False
    assert calls[0].response["accounting"]["exact_cost_usd"] is None
    assert calls[0].request["request_id"] == provider.requests[0].request_id
    assert calls[0].latency_ms == 73
    assert not instance.agents[("game", Seat.LANDLORD)].audit.cost_complete


async def test_pending_multi_tool_cancel_replays_cached_failure_without_reexecution(
    tmp_path,
):
    instance = ToolHarness(tmp_path, "invalid")
    calls = (
        ToolInvocation("rules", "get_rules", {}),
        ToolInvocation("invalid", "submit_action", {"cards": "?", "request_id": "bad"}),
        ToolInvocation("valid", "submit_action", {"cards": "3", "request_id": "good"}),
    )
    provider = instance.provider(script=[response(*calls)])
    instance.external.add(("game", Seat.FARMER_ONE))
    try:
        task = instance.controller.launch("game")
        await wait_for_tool(instance)
        barrier = instance.barriers[("game", Seat.LANDLORD)]
        turn = instance.registry.game("game").turn_runtime()
        await instance.controller.suspend("game")
        assert task.cancelled()
        assert turn.budget.snapshot().queries_left == 15
        assert turn.budget.snapshot().submits_left == 1
        await instance.controller.resume("game")
        await instance.gates[("game", Seat.LANDLORD)].driver.task
        reservation = turn.budget.reserve(
            "probe", CallKind.SUBMIT, request_id="submit:bad"
        )
        assert reservation.outcome == CallOutcome.UNKNOWN
        assert [c.call_id for c in barrier.dispatched] == ["rules", "invalid", "valid"]
        assert len(provider.requests) == 1
        assert turn.budget.snapshot().submits_left == 0
        assert_pending_history(instance)
    finally:
        await instance.close()


async def wait_for_tool(instance):
    # 工厂在驱动 Task 首次调度时创建门；用有界供应商事件通知避免 sleep/poll。
    gate = asyncio.Event()
    provider = instance.providers[("game", Seat.LANDLORD)]
    provider.on_request = lambda _request: gate.set()
    await gate.wait()
    barrier = instance.barriers[("game", Seat.LANDLORD)]
    await barrier.entered.wait()


def assert_pending_history(instance):
    agent = instance.agents[("game", Seat.LANDLORD)]
    tools = [message for message in agent.history if message.get("role") == "tool"]
    assert [message["tool_call_id"] for message in tools] == [
        "rules",
        "invalid",
        "valid",
    ]
    assert event_types(instance).count("ActionRejected") == 1
    assert event_types(instance).count("ActionPlayed") == 1
    rows = instance.registry.database.connection.execute(
        "SELECT request_id FROM action_requests ORDER BY request_id"
    ).fetchall()
    assert [row[0] for row in rows] == ["bad", "good"]


async def test_unknown_uncached_query_is_never_blindly_reexecuted(tmp_path):
    instance = ToolHarness(tmp_path, "query", before=True)
    provider = instance.provider(
        script=[response(ToolInvocation("query", "get_rules", {}), submit())]
    )
    try:
        instance.controller.launch("game")
        await wait_for_tool(instance)
        turn = instance.registry.game("game").turn_runtime()
        await instance.controller.suspend("game")
        barrier = instance.barriers[("game", Seat.LANDLORD)]
        await instance.controller.resume("game")
        with pytest.raises(UncertainExecutionError):
            await instance.gates[("game", Seat.LANDLORD)].driver.task
        assert barrier.dispatched == []
        assert len(provider.requests) == 1
        assert turn.budget.snapshot().queries_left == 15
        assert event_types(instance).count("ToolCalled") == 0
        assert (
            instance.registry.game("game").engine.state.status == GameStatus.SUSPENDED
        )
    finally:
        await instance.close()


async def test_backoff_cancel_is_single_suspend_and_never_auto_resumes(tmp_path):
    backoff = BackoffGate()
    policy = DriverPolicy(RetryPolicy(2, 10, 20), backoff.wait)
    instance = ControlHarness(tmp_path, policy=policy)
    error = RetryableProviderError(ProviderFailure.RATE_LIMIT, "offline platform")
    provider = instance.provider(script=[error, response(submit())])
    provider.on_request = lambda _request: instance.clock.advance(70)
    instance.external.add(("game", Seat.FARMER_ONE))
    try:
        task = instance.controller.launch("game")
        await backoff.entered.wait()
        game = instance.registry.game("game")
        before = game.turn_runtime().budget.snapshot()
        assert before.time_left_ms == 120000
        instance.clock.advance(900000)
        await instance.controller.suspend("game")
        assert task.cancelled()
        assert backoff.delays == [10]
        assert game.turn_runtime().budget.snapshot() == before
        assert event_types(instance).count("TurnSuspended") == 1
        assert "TurnResumed" not in event_types(instance)
        assert len(provider.requests) == 1
        await instance.controller.resume("game")
        await instance.gates[("game", Seat.LANDLORD)].driver.task
        assert event_types(instance).count("TurnResumed") == 1
    finally:
        await instance.close()


async def test_provider_exhaustion_is_explicitly_resumable(tmp_path):
    instance = ControlHarness(tmp_path)
    error = RetryableProviderError(ProviderFailure.SERVER, "offline exhausted")
    provider = instance.provider(script=[error, error, response(submit())])
    instance.external.add(("game", Seat.FARMER_ONE))
    try:
        state = await instance.controller.launch("game")
        assert state.status == GameStatus.SUSPENDED
        assert len(provider.requests) == 2
        await instance.controller.suspend("game")
        await instance.controller.resume("game")
        await instance.gates[("game", Seat.LANDLORD)].driver.task
        assert len(provider.requests) == 3
        assert len({request.request_id for request in provider.requests}) == 1
        assert event_types(instance).count("ActionPlayed") == 1
    finally:
        await instance.close()


@pytest.mark.parametrize("kind", ["price", "input"])
async def test_unresolved_price_or_unsafe_input_keeps_hold_and_cannot_restart(
    tmp_path, kind
):
    instance = ControlHarness(tmp_path)
    result = response(submit(taunt="sk-synthetic-secret"))
    if kind == "price":
        result = response(submit(), usage=None)
    provider = instance.provider(script=[result])
    try:
        error = ValueError
        if kind == "price":
            error = PricingError
        with pytest.raises(error):
            await instance.controller.launch("game")
        gate = instance.gates[("game", Seat.LANDLORD)]
        bridge = gate.bridge
        await instance.controller.suspend("game")
        with pytest.raises(GameBoundaryError, match="尚未解除"):
            await instance.controller.resume("game")
        with pytest.raises(GameBoundaryError):
            instance.controller.launch("game")
        assert gate.bridge is bridge and gate.owns_suspension()
        assert gate.driver.manual_hold and gate.driver.task.done()
        assert len(provider.requests) == 1
        assert event_types(instance).count("TurnSuspended") == 1
        assert "TurnResumed" not in event_types(instance)
    finally:
        await instance.close()
