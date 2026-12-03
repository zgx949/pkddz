"""T20 F1/F3：已收到事实先暂存、真实审计恢复恰一次及完整失败usage。"""

import asyncio
import sqlite3

import pytest
from tests.agents.runtime.base_fixtures import (
    PRICE,
    BlockingProvider,
    Harness,
    response,
    submit,
)

from pkddz.agents.audit import agent_logging
from pkddz.agents.audit.agent_cost import Usage
from pkddz.agents.runtime.agent_types import ProviderFailure, RetryableProviderError
from pkddz.agents.runtime.base import BaseAgent, TurnOutcome
from pkddz.store import read_llm_calls


def deny_audit(connection):
    connection.execute(
        "CREATE TRIGGER deny_llm BEFORE INSERT ON llm_calls "
        "BEGIN SELECT RAISE(ABORT, 'audit insert fault'); END"
    )


async def test_failed_insert_retains_response_until_sql_repair_and_continues_once(
    tmp_path,
):
    original = response(submit("3"))
    harness = Harness(
        tmp_path / "audit-recovery.db",
        [
            (10, original),
            (20, response(submit("4"))),
        ],
    )
    observation = await harness.start()
    deny_audit(harness.connection)
    with pytest.raises(sqlite3.IntegrityError):
        await harness.agent.run_turn(harness.runtime, observation, harness.policy)
    assert not harness.agent.audit.cost_complete
    assert harness.agent.audit.known_cost_usd == 0
    assert len(harness.provider.requests) == 1
    assert harness.boundary.calls == []
    original.calls[0].arguments["cards"] = "4"
    with pytest.raises(sqlite3.IntegrityError):
        await harness.agent.resume()
    assert not harness.agent.audit.cost_complete
    harness.connection.execute("DROP TRIGGER deny_llm")
    await harness.agent.resume()
    assert harness.agent.audit.cost_complete
    assert await harness.agent.run_turn(
        harness.runtime, observation, harness.policy
    ) == (TurnOutcome.ACCEPTED)
    _assert_original_response_once(harness)


def _assert_original_response_once(harness):
    calls = read_llm_calls(harness.connection, "game")
    assert len(calls) == 1
    assert len(harness.provider.requests) == 1
    assert harness.agent.audit.known_cost_usd == PRICE.cost(Usage(100, 20, 10))
    assert harness.agent.audit.cost_complete
    played = [event for event in harness.events() if event["type"] == "ActionPlayed"]
    assert len(played) == 1
    assert played[0]["payload"]["move"]["text"] == "3"
    assert harness.runtime.budget.snapshot().submits_left == 1
    assert calls[0].request["attempt_id"] == harness.provider.requests[0].attempt_id


async def test_exception_after_durable_append_reconciles_identical_attempt_once(
    tmp_path, monkeypatch
):
    harness = Harness(tmp_path / "post-commit-audit.db", [(10, response(submit()))])
    actual_append = agent_logging.append_llm_call
    writes = []

    def append_then_raise(connection, call, *, secrets):
        call_id = actual_append(connection, call, secrets=secrets)
        writes.append(call_id)
        raise sqlite3.OperationalError("after durable audit insert")

    monkeypatch.setattr(agent_logging, "append_llm_call", append_then_raise)
    observation = await harness.start()
    with pytest.raises(sqlite3.OperationalError):
        await harness.agent.run_turn(harness.runtime, observation, harness.policy)
    assert not harness.agent.audit.cost_complete
    assert len(read_llm_calls(harness.connection, "game")) == 1
    await harness.agent.resume()
    assert await harness.agent.run_turn(
        harness.runtime, observation, harness.policy
    ) == (TurnOutcome.ACCEPTED)
    assert len(writes) == 1
    _assert_original_response_once(harness)


async def test_audit_failure_then_platform_retry_preserves_both_actual_costs(tmp_path):
    error = RetryableProviderError(
        ProviderFailure.SERVER, "outer generic", usage=Usage(50, 2, 5)
    )
    error.__cause__ = ConnectionError("origin-specific-cause")
    harness = Harness(
        tmp_path / "failed-error-audit.db",
        [
            (5000, error),
            (7, response(submit())),
        ],
    )
    observation = await harness.start()
    deny_audit(harness.connection)
    with pytest.raises(sqlite3.IntegrityError):
        await harness.agent.run_turn(harness.runtime, observation, harness.policy)
    assert harness.runtime.budget.snapshot().time_left_ms == 120000
    assert not harness.agent.audit.cost_complete
    harness.connection.execute("DROP TRIGGER deny_llm")
    await harness.agent.resume()
    assert await harness.agent.run_turn(
        harness.runtime, observation, harness.policy
    ) == (TurnOutcome.ACCEPTED)
    calls = read_llm_calls(harness.connection, "game")
    assert len(calls) == 2
    assert calls[0].response["usage"] == {
        "input_tokens": 50,
        "output_tokens": 2,
        "cached_input_tokens": 5,
    }
    assert calls[0].response["accounting"]["exact_cost_usd"] == "0.0001085"
    assert calls[0].response["error"]["platform_failure"] == "5xx"
    assert "origin-specific-cause" in calls[0].error
    assert harness.agent.audit.known_cost_usd == (
        PRICE.cost(Usage(50, 2, 5)) + PRICE.cost(Usage(100, 20, 10))
    )
    assert len({request.request_id for request in harness.provider.requests}) == 1
    assert harness.runtime.budget.snapshot().time_left_ms == 119993


async def test_cancel_still_propagates_when_audit_insert_fails(tmp_path):
    harness = Harness(tmp_path / "cancel-audit.db", [])
    provider = BlockingProvider(harness.clock)
    harness.agent = BaseAgent(
        provider, harness.boundary, harness.agent.audit.config, harness.settings
    )
    observation = await harness.start()
    deny_audit(harness.connection)
    task = asyncio.create_task(
        harness.agent.run_turn(harness.runtime, observation, harness.policy)
    )
    await provider.entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert task.cancelled()
    assert not harness.agent.audit.cost_complete
    assert harness.runtime.budget.snapshot().time_left_ms == 119960
    harness.connection.execute("DROP TRIGGER deny_llm")
    await harness.agent.resume()
    calls = read_llm_calls(harness.connection, "game")
    assert len(calls) == 1
    assert "CancelledError" in calls[0].error
    assert calls[0].response["accounting"]["complete"] is False
