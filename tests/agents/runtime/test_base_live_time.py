"""T20 F2：真正生成等待期间由 T09 读取真实 T11，并验证分类后退款。"""

import asyncio

import pytest
from tests.agents.runtime.base_fixtures import Harness, response, submit

from pkddz.agents.runtime.agent_types import ProviderFailure, RetryableProviderError
from pkddz.agents.runtime.base import BaseAgent, TurnOutcome
from pkddz.engine import GameStatus


class PendingProvider:
    """一个可控制的未决尝试，然后正常提交；不伪造预算或观测。"""

    def __init__(self, outcome):
        """用 event 保留真实异步等待。"""
        self.outcome = outcome
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.requests = []

    async def complete(self, request):
        """首尝试显式释放；后续成功，不使用真实 sleep。"""
        self.requests.append(request)
        if len(self.requests) > 1:
            return response(submit())
        self.entered.set()
        await self.release.wait()
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


@pytest.mark.parametrize("kind", list(ProviderFailure))
async def test_live_observations_then_platform_refund_preserve_raw_monotonicity(
    tmp_path, kind
):
    harness = Harness(tmp_path / "pending-platform.db", [])
    error = RetryableProviderError(kind, "confirmed platform interval")
    provider = PendingProvider(error)
    harness.agent = BaseAgent(
        provider, harness.boundary, harness.agent.audit.config, harness.settings
    )
    observation = await harness.start()
    task = asyncio.create_task(
        harness.agent.run_turn(harness.runtime, observation, harness.policy)
    )
    await provider.entered.wait()
    _observe_pending(harness)
    provider.release.set()
    assert await task == TurnOutcome.ACCEPTED
    assert harness.runtime.budget.snapshot().time_left_ms == 120000
    assert harness.runtime.clock.raw() == 120101
    assert harness.runtime.budget.snapshot().queries_left == 16
    assert harness.runtime.budget.snapshot().submits_left == 1
    assert provider.requests[0].request_id == provider.requests[1].request_id
    assert provider.requests[0].attempt_id != provider.requests[1].attempt_id


def _observe_pending(harness):
    harness.clock.now = 60000
    assert harness.observation()["budget"]["time_left_ms"] == 60000
    harness.clock.now = 120001
    assert harness.observation()["budget"]["time_left_ms"] == 0
    assert harness.runtime.budget.snapshot().time_left_ms == 0
    assert harness.boundary.engine.state.status == GameStatus.PLAYING


async def test_live_late_success_forfeits_and_unknown_error_is_not_refunded(tmp_path):
    await _pending_failure_case(tmp_path / "late-success.db", response(submit()))
    await _pending_failure_case(tmp_path / "late-unknown.db", ValueError("unknown"))


async def _pending_failure_case(path, outcome):
    harness = Harness(path, [])
    provider = PendingProvider(outcome)
    harness.agent = BaseAgent(
        provider, harness.boundary, harness.agent.audit.config, harness.settings
    )
    observation = await harness.start()
    task = asyncio.create_task(
        harness.agent.run_turn(harness.runtime, observation, harness.policy)
    )
    await provider.entered.wait()
    _observe_pending(harness)
    provider.release.set()
    if isinstance(outcome, BaseException):
        with pytest.raises(ValueError):
            await task
        await harness.agent.resume()
        result = await harness.agent.run_turn(
            harness.runtime, observation, harness.policy
        )
    else:
        result = await task
    assert result == TurnOutcome.FORFEITED
    assert harness.runtime.budget.snapshot().time_left_ms == 0
    assert harness.boundary.calls == []


async def test_cancelling_observed_provider_interval_charges_waiting_time(tmp_path):
    harness = Harness(tmp_path / "cancel-live.db", [])
    provider = PendingProvider(response(submit()))
    harness.agent = BaseAgent(
        provider, harness.boundary, harness.agent.audit.config, harness.settings
    )
    observation = await harness.start()
    task = asyncio.create_task(
        harness.agent.run_turn(harness.runtime, observation, harness.policy)
    )
    await provider.entered.wait()
    harness.clock.now = 60000
    assert harness.observation()["budget"]["time_left_ms"] == 60000
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    harness.clock.now += 900000
    assert harness.runtime.budget.snapshot().time_left_ms == 60000
    await harness.agent.resume()
    harness.clock.now += 11
    assert harness.runtime.budget.snapshot().time_left_ms == 59989
