"""T20 注入边界与单 asyncio 模型的安全回归。"""

import asyncio
from dataclasses import replace

import pytest
from tests.agents.runtime.base_fixtures import Clock, Harness, response, submit

from pkddz.agents.runtime.agent_clock import ProviderClock, TurnRuntime
from pkddz.agents.runtime.agent_types import AgentIdentity, RetryPolicy, ToolInvocation
from pkddz.agents.runtime.base import TurnOutcome
from pkddz.engine import BudgetClockError, CallKind, Seat


@pytest.mark.parametrize("value", [True, -1, 1.5])
def test_invalid_raw_clock_rejected(value):
    clock = Clock()
    clock.now = value
    with pytest.raises(BudgetClockError):
        ProviderClock(clock)


def test_raw_clock_cannot_go_backward_or_reenter():
    raw = Clock()
    runtime = TurnRuntime(1, raw)
    clock, budget = runtime.clock, runtime.budget
    budget.begin_timing("one")
    with pytest.raises(ValueError, match="计时"):
        budget.begin_timing("two")
    raw.now = 20
    assert clock() == 20
    assert budget.snapshot().time_left_ms == 119980
    budget.finish_timing("one", platform_failure=True)
    assert clock() == 20
    assert budget.snapshot().time_left_ms == 120000
    raw.now = 10
    with pytest.raises(BudgetClockError):
        clock()


@pytest.mark.parametrize("arguments", [(0, 1, 2), (True, 1, 2), (1, -1, 2)])
def test_retry_policy_rejects_invalid_configuration(arguments):
    with pytest.raises(ValueError):
        RetryPolicy(*arguments)


def test_retry_backoff_exactly_caps_and_rejects_invalid_attempt():
    policy = RetryPolicy(5, 2, 7)
    assert [policy.delay(attempt) for attempt in range(1, 6)] == [2, 4, 7, 7, 7]
    with pytest.raises(ValueError):
        policy.delay(0)


def test_identity_and_provider_tool_ids_are_validated():
    with pytest.raises(ValueError, match="Seat"):
        AgentIdentity("game", 0, "agent", "model")
    with pytest.raises(ValueError):
        ToolInvocation("", "submit_action", {})
    with pytest.raises(ValueError, match="重复"):
        response(submit(), submit())


async def test_invalid_tool_result_settles_unknown_instead_of_hanging(tmp_path):
    harness = Harness(tmp_path / "bad-result.db", [(0, response(submit()))])

    async def invalid_result(call):
        assert call.name == "submit_action"

    harness.boundary.script.append(invalid_result)
    with pytest.raises(TypeError, match="ToolResult"):
        await harness.run()
    await harness.agent.resume()
    harness.runtime.budget.reserve("probe", CallKind.QUERY)
    harness.runtime.budget.commit("probe", reason="unknown result settled")
    assert harness.runtime.budget.snapshot().submits_left == 1


async def test_local_seat_identity_metadata_cannot_contain_credentials(tmp_path):
    harness = Harness(tmp_path / "bad-identity.db", [])
    identity = AgentIdentity("game", Seat.LANDLORD, "sk-synthetic-only", "model")
    with pytest.raises(ValueError, match="凭证"):
        replace(harness.agent.audit.config, identity=identity)
    assert harness.provider.requests == []


async def test_wrong_turn_rejects_before_provider_and_context_is_not_shared(tmp_path):
    first = Harness(tmp_path / "first.db", [(1, response(submit()))])
    second = Harness(
        tmp_path / "second.db", [(2, response(submit()))], game_id="second"
    )
    assert await asyncio.gather(first.run(), second.run()) == [
        TurnOutcome.ACCEPTED,
        TurnOutcome.ACCEPTED,
    ]
    assert first.runtime.budget.snapshot().time_left_ms == 119999
    assert second.runtime.budget.snapshot().time_left_ms == 119998
    assert first.agent.history[1]["observation"]["game_id"] == "game"
    assert second.agent.history[1]["observation"]["game_id"] == "second"
