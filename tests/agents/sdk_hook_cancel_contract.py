"""T21 N6：真实公开hook取消在发送与成功交付前停止，保留旧计数主动新调用。"""

import asyncio
import json
from dataclasses import replace

import httpx2
import pytest
from sdk_cancel_contract import _assert_audit, _enqueue_submit, _finish_task
from sdk_fixtures import KEY
from sdk_integration import game_agent
from sdk_local_error_contract import preserve
from sdk_observer_support import BodyStream, CloseFault, enqueue_body
from tool_repair_support import raw_storage
from tool_support import Table

from pkddz.agents import DriverPolicy, RetryPolicy
from pkddz.store import read_llm_calls

PHASES = ("request", "response-before", "response-after")
MARKER = "sk-SyntheticHookCancellationOnly46"


def _stop_hook(adapter, phase):
    calls = []

    async def stop(_value):
        calls.append(asyncio.current_task().cancel(MARKER))

    kind = "request"
    if phase != "request":
        kind = "response"
    hooks = adapter.http.client.event_hooks[kind]
    if phase == "response-before":
        hooks.insert(0, stop)
    else:
        hooks.append(stop)
    return stop, hooks, calls


def _assert_empty_session(adapter):
    assert adapter.provider.session.replies == {}
    assert adapter.provider.session.native_ids == {}
    assert not adapter.provider.session.is_busy
    assert not adapter.http.guard.pending and not adapter.http.guard.has_network_failure
    assert (
        adapter.http.guard.cancellation.task
        is adapter.http.guard.cancellation.error
        is None
    )


def _record_cancel(table, agent, bridge, adapter, output):
    rows = read_llm_calls(table.connection, "game")
    _assert_audit(rows, agent, bridge, table)
    assert MARKER not in json.dumps(rows[0].model_dump(mode="json"))
    assert MARKER.encode() not in raw_storage(table)
    preserve(table, rows, adapter, output)


async def _run_cancel_round(adapter, table, phase, output):
    agent, bridge, observation = await game_agent(adapter, table)
    policy = DriverPolicy(RetryPolicy(max_attempts=2, backoff_base_ms=17), bridge.wait)
    task = asyncio.create_task(agent.run_turn(bridge.runtime, observation, policy))
    try:
        with pytest.raises(asyncio.CancelledError):
            await task
        assert task.cancelled() and task.cancelling() == 1
        assert len(adapter.requests) == int(phase != "request")
        _assert_empty_session(adapter)
        _record_cancel(table, agent, bridge, adapter, output)
    finally:
        await _finish_task(task)


@pytest.mark.parametrize("phase", PHASES)
@pytest.mark.parametrize("cached", (False, True))
async def check_hook_cancel_round(adapter, phase, cached, tmp_path):
    _enqueue_submit(adapter, "must-not-play-after-hook-stop")
    _status, document = adapter.script.pop()
    stream = BodyStream(document)
    responses = []
    enqueue_body(adapter, stream, responses, cached=cached)
    stop, hooks, calls = _stop_hook(adapter, phase)
    table = Table(tmp_path / "hook-cancel.db", secrets=(KEY,))
    try:
        await _run_cancel_round(adapter, table, phase, tmp_path)
        assert calls == [True]
        count = int(phase != "request")
        assert len(responses) == stream.iterations == stream.generator_closes == count
        assert stream.closes == count
    finally:
        hooks.remove(stop)
        table.close()


@pytest.mark.parametrize("failure", ("read", "close"))
async def check_hook_cancel_with_io(adapter, failure, tmp_path):
    _enqueue_submit(adapter, "must-not-retry-after-hook-stop")
    _status, document = adapter.script.pop()
    if failure == "read":
        stream = BodyStream(document, failure=httpx2.ReadTimeout)
    else:
        stream = CloseFault(document)
    responses = []
    enqueue_body(adapter, stream, responses)
    stop, hooks, calls = _stop_hook(adapter, "response-before")
    table = Table(tmp_path / "hook-cancel-io.db", secrets=(KEY,))
    try:
        await _run_cancel_round(adapter, table, "response-before", tmp_path)
        assert calls == [True] and adapter.http.guard.cancellation.cleanup_failed
        assert len(responses) == stream.iterations == stream.generator_closes == 1
        assert stream.closes == 1
    finally:
        hooks.remove(stop)
        table.close()


@pytest.mark.parametrize("phase", PHASES)
async def check_explicit_call_after_hook_cancel(adapter, phase):
    adapter.enqueue(text="cancelled native response must not commit")
    stop, hooks, calls = _stop_hook(adapter, phase)

    async def caller():
        with pytest.raises(asyncio.CancelledError) as caught:
            await adapter.provider.complete(adapter.request())
        assert caught.value.args == (MARKER,)
        assert caught.value.__cause__ is caught.value.__context__ is None
        assert asyncio.current_task().cancelling() == 1
        _assert_empty_session(adapter)
        hooks.remove(stop)
        adapter.script.clear()
        adapter.enqueue(text="explicit next call")
        result = await adapter.provider.complete(
            replace(adapter.request(), request_id="explicit-next-call")
        )
        assert result.text == "explicit next call" and result.usage is not None
        assert len(adapter.provider.session.replies) == 1
        assert asyncio.current_task().cancelling() == 1

    task = asyncio.create_task(caller())
    try:
        await task
        assert calls == [True] and not task.cancelled()
        assert len(adapter.requests) == int(phase != "request") + 1
        assert adapter.http.guard.cancellation.task is None
    finally:
        await _finish_task(task)
        if stop in hooks:
            hooks.remove(stop)
