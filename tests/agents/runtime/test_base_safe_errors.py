"""T20 F5：公开标准异常输出、因果图和取消传播均不能携带已知凭证。"""

import asyncio
import sqlite3
import traceback
from uuid import uuid4

import pytest
from tests.agents.runtime.base_fixtures import Harness, response, submit

from pkddz.agents.audit import agent_logging
from pkddz.agents.runtime.agent_types import ProviderFailure, RetryableProviderError
from pkddz.agents.runtime.base import TurnOutcome
from pkddz.store import read_llm_calls


@pytest.mark.parametrize("location", ["message", "cause", "context", "notes", "group"])
async def test_public_trace_and_persisted_error_graph_are_safe(tmp_path, location):
    marker = "private-" + uuid4().hex
    error = _sensitive_error(location, marker)
    harness = Harness(tmp_path / "safe-errors.db", [(13, error)], secrets=(marker,))
    with pytest.raises(BaseException) as caught:
        await harness.run()
    trace = "".join(traceback.format_exception(caught.value))
    assert marker not in trace
    assert marker not in str(_all_error_fields(caught.value))
    assert "[REDACTED]" in trace
    assert not harness.boundary.faults
    assert harness.runtime.budget.snapshot().time_left_ms == 119987
    call = read_llm_calls(harness.connection, "game")[0]
    assert marker not in str(call.model_dump())
    assert "[REDACTED]" in call.error


def _sensitive_error(location, marker):
    error = RuntimeError("outer detail")
    if location == "message":
        return RuntimeError(marker)
    if location == "cause":
        error.__cause__ = ValueError(marker)
    if location == "context":
        error.__context__ = ConnectionError(marker)
    if location == "notes":
        error.add_note(marker)
    if location == "group":
        return ExceptionGroup("outer group", [ValueError(marker)])
    return error


def _all_error_fields(error):
    # 只遍历安全链的属性，确认不是简单 from None 隐藏了原秘密 context。
    fields = [error.args, getattr(error, "__notes__", ())]
    if error.__cause__ is not None:
        fields.extend(_all_error_fields(error.__cause__))
    if error.__context__ is not None:
        fields.extend(_all_error_fields(error.__context__))
    if isinstance(error, BaseExceptionGroup):
        fields.extend(_group_fields(error))
    return fields


def _group_fields(error):
    return [_all_error_fields(child) for child in error.exceptions]


async def test_sensitive_platform_cause_keeps_classification_and_safe_exhaustion(
    tmp_path,
):
    marker = "private-" + uuid4().hex
    error = RetryableProviderError(ProviderFailure.SERVER, "outer generic")
    error.__cause__ = ConnectionError(marker)
    error.add_note(marker)
    harness = Harness(
        tmp_path / "safe-platform.db", [(10, error)] * 3, secrets=(marker,)
    )
    assert await harness.run() == TurnOutcome.SUSPENDED
    outer = harness.agent.suspension_error
    assert isinstance(outer.__cause__, RetryableProviderError)
    assert outer.__cause__.kind == ProviderFailure.SERVER
    assert marker not in "".join(traceback.format_exception(outer))
    assert marker not in str(_all_error_fields(outer))
    call = read_llm_calls(harness.connection, "game")[0]
    assert call.response["error"]["platform_failure"] == "5xx"
    assert marker not in str(call.model_dump())


async def test_sensitive_sql_exception_after_durable_audit_is_safe_and_recoverable(
    tmp_path, monkeypatch
):
    marker = "private-" + uuid4().hex
    harness = Harness(
        tmp_path / "safe-sql.db", [(5, response(submit()))], secrets=(marker,)
    )
    actual_append = agent_logging.append_llm_call

    def after_append(connection, call, *, secrets):
        actual_append(connection, call, secrets=secrets)
        raise sqlite3.OperationalError(marker)

    monkeypatch.setattr(agent_logging, "append_llm_call", after_append)
    observation = await harness.start()
    with pytest.raises(sqlite3.OperationalError) as caught:
        await harness.agent.run_turn(harness.runtime, observation, harness.policy)
    assert marker not in "".join(traceback.format_exception(caught.value))
    assert marker not in str(_all_error_fields(caught.value))
    assert not harness.agent.audit.cost_complete
    await harness.agent.resume()
    assert await harness.agent.run_turn(
        harness.runtime, observation, harness.policy
    ) == (TurnOutcome.ACCEPTED)
    assert len(harness.provider.requests) == 1
    assert len(read_llm_calls(harness.connection, "game")) == 1


async def test_sensitive_cancel_remains_cancel_and_safe(tmp_path):
    marker = "private-" + uuid4().hex
    harness = Harness(
        tmp_path / "safe-cancel.db",
        [
            (17, asyncio.CancelledError(marker)),
        ],
        secrets=(marker,),
    )
    with pytest.raises(asyncio.CancelledError) as caught:
        await harness.run()
    assert marker not in "".join(traceback.format_exception(caught.value))
    assert marker not in str(_all_error_fields(caught.value))
    assert harness.runtime.budget.snapshot().time_left_ms == 119983
    assert "CancelledError" in read_llm_calls(harness.connection, "game")[0].error
