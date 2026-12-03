import asyncio
from dataclasses import replace

import pytest
from tests.agents.runtime.base_fixtures import BlockingProvider, Harness

from pkddz.agents import BaseAgent, LocalFallback, TurnOutcome
from pkddz.core import RulesConfig
from pkddz.engine import Budget
from pkddz.store import read_llm_calls


def enable(harness):
    harness.settings = replace(harness.settings, fallback=LocalFallback(RulesConfig()))
    harness.agent = BaseAgent(
        harness.provider, harness.boundary, harness.agent.audit.config, harness.settings
    )


async def test_absolute_model_deadline_falls_back_with_true_timeout_audit(tmp_path):
    harness = Harness(
        tmp_path / "timeout.db",
        [],
        initial=Budget(
            time_left_ms=100,
            queries_left=16,
            submits_left=2,
        ),
    )
    harness.provider = BlockingProvider(harness.clock)
    enable(harness)
    try:
        assert await asyncio.wait_for(harness.run(), 1) == TurnOutcome.ACCEPTED
        assert harness.provider.was_cancelled and not harness.boundary.faults
        rows = read_llm_calls(harness.connection, "game")
        assert rows and "超时" in rows[0].error
        assert harness.boundary.calls[-1].name == "submit_action"
    finally:
        harness.connection.close()


async def test_user_cancellation_never_submits_a_fallback(tmp_path):
    harness = Harness(tmp_path / "cancel.db", [])
    harness.provider = BlockingProvider(harness.clock)
    enable(harness)
    task = asyncio.create_task(harness.run())
    try:
        await harness.provider.entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not harness.boundary.calls and not harness.boundary.faults
        assert harness.provider.was_cancelled
    finally:
        await asyncio.gather(task, return_exceptions=True)
        harness.connection.close()
