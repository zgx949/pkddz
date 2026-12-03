"""T20 平台归责、有限重试、稳定逻辑身份和取消收尾回归。"""

import asyncio

import pytest
from tests.agents.runtime.base_fixtures import (
    BlockingProvider,
    Harness,
    response,
    submit,
)

from pkddz.agents.runtime.agent_types import (
    AgentFault,
    ProviderFailure,
    RetryableProviderError,
    ToolInvocation,
    UncertainExecutionError,
)
from pkddz.agents.runtime.base import BaseAgent, TurnOutcome
from pkddz.engine import Budget, CallKind, GameStatus
from pkddz.store import read_llm_calls


@pytest.mark.parametrize("kind", list(ProviderFailure))
async def test_provider_failure_refunds_time_then_success_counts_once(tmp_path, kind):
    platform = RetryableProviderError(kind, "synthetic failure")
    harness = Harness(
        tmp_path / "retry.db",
        [
            (8000, platform),
            (25, response(submit())),
        ],
    )
    assert await harness.run() == TurnOutcome.ACCEPTED
    assert harness.runtime.budget.snapshot() == Budget(
        time_left_ms=119975, queries_left=16, submits_left=1
    )
    first, second = harness.provider.requests
    assert first.request_id == second.request_id
    assert first.attempt_id != second.attempt_id
    assert first.messages == second.messages
    assert harness.clock.delays == [100]
    assert all(before == after for before, after in harness.clock.snapshots)
    assert harness.boundary.faults == []
    calls = read_llm_calls(harness.connection, "game")
    assert [call.latency_ms for call in calls] == [8000, 25]
    assert kind.value in harness.boundary.suspensions[0]
    assert [event["type"] for event in harness.events()][3:5] == [
        "TurnSuspended",
        "TurnResumed",
    ]


async def test_exhaustion_persists_suspended_and_manual_resume_keeps_request(tmp_path):
    error = RetryableProviderError(ProviderFailure.SERVER, "last platform cause")
    harness = Harness(
        tmp_path / "exhaust.db",
        [
            (50, error),
            (60, error),
            (70, error),
            (40, response(submit())),
        ],
    )
    observation = await harness.start()
    assert await harness.agent.run_turn(
        harness.runtime, observation, harness.policy
    ) == (TurnOutcome.SUSPENDED)
    assert harness.boundary.engine.state.status == GameStatus.SUSPENDED
    assert harness.agent.suspension_error.__cause__ is error
    assert harness.runtime.budget.snapshot() == Budget(
        time_left_ms=120000, queries_left=16, submits_left=2
    )
    harness.clock.now += 900000
    assert harness.runtime.budget.snapshot().time_left_ms == 120000
    assert harness.clock.delays == [100, 150]
    assert harness.boundary.faults == []
    assert len(harness.provider.requests) == 3
    assert await harness.agent.run_turn(
        harness.runtime, observation, harness.policy
    ) == (TurnOutcome.SUSPENDED)
    assert len(harness.provider.requests) == 3
    await harness.agent.resume()
    assert await harness.agent.run_turn(
        harness.runtime, observation, harness.policy
    ) == (TurnOutcome.ACCEPTED)
    assert harness.runtime.budget.snapshot().time_left_ms == 119960
    assert len({request.request_id for request in harness.provider.requests}) == 1
    assert len({request.attempt_id for request in harness.provider.requests}) == 4


async def test_unknown_provider_failure_is_not_refunded_or_player_forfeited(tmp_path):
    error = RuntimeError("unclassified synthetic error")
    harness = Harness(tmp_path / "unknown.db", [(60, error)])
    with pytest.raises(RuntimeError) as caught:
        await harness.run()
    assert caught.value is error
    assert harness.runtime.budget.snapshot().time_left_ms == 119940
    assert harness.boundary.engine.state.status == GameStatus.SUSPENDED
    assert harness.boundary.faults == []
    assert harness.clock.delays == []
    assert harness.events()[-1]["payload"]["cause"] == "manual"
    assert len(read_llm_calls(harness.connection, "game")) == 1


async def test_unclassified_timeout_is_not_automatically_player_fault(tmp_path):
    error = TimeoutError("SDK timeout requires explicit classification")
    harness = Harness(tmp_path / "sdk-timeout.db", [(10, error)])
    with pytest.raises(TimeoutError) as caught:
        await harness.run()
    assert caught.value is error
    assert harness.boundary.faults == []
    assert harness.runtime.budget.snapshot().time_left_ms == 119990


async def test_real_tool_reserve_rollback_retry_commit_and_new_call(tmp_path):
    query = ToolInvocation("query", "get_observation", {})
    harness = Harness(
        tmp_path / "tool-retry.db",
        [
            (5, response(query)),
            (7, response(submit())),
        ],
    )
    observed = []

    async def failed(call):
        observed.append((call.arguments, harness.runtime.budget.snapshot()))
        harness.clock.now += 1000
        raise RetryableProviderError(ProviderFailure.NETWORK, "tool transport")

    harness.boundary.script.append(failed)
    assert await harness.run() == TurnOutcome.ACCEPTED
    assert observed[0][1].queries_left == 15
    assert harness.runtime.budget.snapshot() == Budget(
        time_left_ms=119988, queries_left=15, submits_left=1
    )
    assert len(harness.boundary.calls) == 3
    events = harness.events()
    assert len([event for event in events if event["type"] == "ToolCalled"]) == 2
    assert harness.clock.delays == [100]


async def test_unknown_tool_error_commits_and_prevents_blind_reexecution(tmp_path):
    harness = Harness(tmp_path / "tool-unknown.db", [(0, response(submit()))])
    error = ValueError("unknown after potential side effects")

    async def failed(call):
        assert call.name == "submit_action"
        harness.clock.now += 30
        raise error

    harness.boundary.script.append(failed)
    observation = await harness.start()
    with pytest.raises(ValueError) as caught:
        await harness.agent.run_turn(harness.runtime, observation, harness.policy)
    assert caught.value is error
    assert harness.runtime.budget.snapshot().submits_left == 1
    await harness.agent.resume()
    with pytest.raises(UncertainExecutionError):
        await harness.agent.run_turn(harness.runtime, observation, harness.policy)
    assert len(harness.boundary.calls) == 1
    assert harness.boundary.faults == []
    # 没有悬挂预留；不同新调用可由账户准入，当前未知调用仍须人工恢复缓存。
    harness.runtime.budget.resume()
    harness.runtime.budget.reserve("probe", CallKind.QUERY)
    harness.runtime.budget.commit("probe", reason="no pending reservation")


async def test_cancel_provider_preserves_exception_logs_and_suspends(tmp_path):
    harness = Harness(tmp_path / "cancel-provider.db", [])
    provider = BlockingProvider(harness.clock)
    harness.agent = BaseAgent(
        provider, harness.boundary, harness.agent.audit.config, harness.settings
    )
    observation = await harness.start()
    task = asyncio.create_task(
        harness.agent.run_turn(harness.runtime, observation, harness.policy)
    )
    await provider.entered.wait()
    with pytest.raises(RuntimeError, match="重入"):
        await harness.agent.run_turn(harness.runtime, observation, harness.policy)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert provider.was_cancelled
    assert harness.boundary.engine.state.status == GameStatus.SUSPENDED
    assert harness.runtime.budget.snapshot().time_left_ms == 119960
    assert harness.runtime.budget.snapshot().queries_left == 16
    call = read_llm_calls(harness.connection, "game")[0]
    assert "CancelledError" in call.error


async def test_cancel_tool_commits_unknown_and_no_pending_reservation(tmp_path):
    harness = Harness(tmp_path / "cancel-tool.db", [(0, response(submit()))])
    entered = asyncio.Event()
    release = asyncio.Event()

    async def blocked(call):
        assert call.name == "submit_action"
        entered.set()
        await release.wait()

    harness.boundary.script.append(blocked)
    observation = await harness.start()
    task = asyncio.create_task(
        harness.agent.run_turn(harness.runtime, observation, harness.policy)
    )
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert harness.runtime.budget.snapshot().submits_left == 1
    assert harness.boundary.faults == []
    await harness.agent.resume()
    harness.runtime.budget.reserve("probe", CallKind.QUERY)
    harness.runtime.budget.commit("probe", reason="cancellation settled")


async def test_cancel_backoff_keeps_platform_refund_and_suspended(tmp_path):
    harness = Harness(
        tmp_path / "cancel-backoff.db",
        [
            (70, RetryableProviderError(ProviderFailure.RATE_LIMIT, "synthetic")),
        ],
    )
    entered = asyncio.Event()
    release = asyncio.Event()

    async def blocked(milliseconds):
        assert milliseconds == 100
        entered.set()
        await release.wait()

    policy = type(harness.policy)(harness.policy.retry, blocked)
    observation = await harness.start()
    task = asyncio.create_task(
        harness.agent.run_turn(harness.runtime, observation, policy)
    )
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert harness.runtime.budget.snapshot().time_left_ms == 120000
    assert harness.boundary.engine.state.status == GameStatus.SUSPENDED
    assert len(harness.boundary.suspensions) == 1


async def test_tool_platform_exhaustion_keeps_reservation_refunded(tmp_path):
    harness = Harness(tmp_path / "tool-exhaustion.db", [(5, response(submit()))])
    failure = RetryableProviderError(ProviderFailure.NETWORK, "script transport")

    async def failed(call):
        assert call.arguments["turn_id"] == 1
        harness.clock.now += 1000
        raise failure

    harness.boundary.script.extend([failed, failed, failed])
    assert await harness.run() == TurnOutcome.SUSPENDED
    assert harness.agent.suspension_error.__cause__ is failure
    assert len(harness.provider.requests) == 1
    assert len(harness.boundary.calls) == 3
    assert harness.boundary.calls[0] == harness.boundary.calls[-1]
    assert harness.runtime.budget.snapshot() == Budget(
        time_left_ms=119995, queries_left=16, submits_left=2
    )
    assert harness.boundary.faults == []
    assert not any(event["type"] == "GameForfeited" for event in harness.events())


async def test_trusted_tool_fault_commits_then_real_t10_forfeits(tmp_path):
    harness = Harness(tmp_path / "tool-fault.db", [(1, response(submit()))])

    async def failed(call):
        assert call.name == "submit_action"
        raise AgentFault("tool_budget")

    harness.boundary.script.append(failed)
    assert await harness.run() == TurnOutcome.FORFEITED
    assert harness.runtime.budget.snapshot().submits_left == 1
    assert harness.events()[-1]["payload"]["cause"] == "tool_budget"


async def test_cancellation_after_commit_uses_trusted_cache_on_resume(tmp_path):
    harness = Harness(tmp_path / "cancel-after-commit.db", [(1, response(submit()))])

    async def cancelled(call):
        args = call.arguments
        await harness.boundary.engine.submit(
            harness.identity.seat, args["turn_id"], args["request_id"], args["cards"]
        )
        raise asyncio.CancelledError

    harness.boundary.script.append(cancelled)
    observation = await harness.start()
    with pytest.raises(asyncio.CancelledError):
        await harness.agent.run_turn(harness.runtime, observation, harness.policy)
    assert harness.runtime.budget.snapshot().submits_left == 1
    await harness.agent.resume()
    assert await harness.agent.run_turn(
        harness.runtime, observation, harness.policy
    ) == (TurnOutcome.ACCEPTED)
    assert len(harness.boundary.calls) == 1
    assert harness.runtime.budget.snapshot().submits_left == 1
    assert (
        len([event for event in harness.events() if event["type"] == "ActionPlayed"])
        == 1
    )


async def test_async_timeout_guard_cancels_pending_provider(tmp_path, monkeypatch):
    harness = Harness(
        tmp_path / "timeout-guard.db",
        [],
        initial=Budget(time_left_ms=1, queries_left=16, submits_left=2),
    )
    provider = BlockingProvider(harness.clock)
    harness.agent = BaseAgent(
        provider, harness.boundary, harness.agent.audit.config, harness.settings
    )
    timeout = asyncio.timeout

    def immediate_timeout(seconds):
        assert seconds == 0.001
        return timeout(0)

    monkeypatch.setattr(asyncio, "timeout", immediate_timeout)
    assert await harness.run() == TurnOutcome.FORFEITED
    assert provider.was_cancelled
    assert harness.boundary.faults == ["timeout"]
    assert harness.boundary.engine.state.status == GameStatus.FORFEITED
    assert "AgentFaultError" in read_llm_calls(harness.connection, "game")[0].error


async def test_tool_timeout_guard_settles_reserved_budget(tmp_path, monkeypatch):
    harness = Harness(tmp_path / "tool-timeout.db", [(0, response(submit()))])
    release = asyncio.Event()
    timeout = asyncio.timeout

    async def blocked(call):
        assert call.name == "submit_action"
        await release.wait()

    def immediate_timeout(seconds):
        assert seconds == 120
        return timeout(0)

    harness.boundary.script.append(blocked)
    monkeypatch.setattr(asyncio, "timeout", immediate_timeout)
    assert await harness.run() == TurnOutcome.FORFEITED
    assert harness.boundary.faults == ["timeout"]
    assert harness.runtime.budget.snapshot().submits_left == 1
