"""T21 N7：状态映射错误也须在释放本次取消事实前停止，禁止退避和恢复。"""

import asyncio
import json

import pytest
from sdk_cancel_contract import _assert_audit, _enqueue_submit, _finish_task
from sdk_fixtures import KEY
from sdk_integration import game_agent
from sdk_local_error_contract import preserve
from sdk_observer_support import observed_binding
from sdk_transport_support import TrackedTransport
from tool_repair_support import raw_storage
from tool_support import Table

from pkddz.agents import DriverPolicy, RetryableProviderError, RetryPolicy
from pkddz.agents.agent_messages import safe_json
from pkddz.agents.sdk_http import SDKHTTP
from pkddz.agents.sdk_json import SDKError
from pkddz.store import read_llm_calls

STATUSES = (429, 503, 401)
MARKER = "sk-SyntheticStatusCancellationOnly48"


def _enqueue_error(adapter, status):
    adapter.script.append(
        (
            status,
            {"error": {"code": status, "message": "synthetic official HTTP error"}},
        )
    )


async def _use_factory(adapter, monkeypatch):
    await adapter.provider.aclose()
    transport = TrackedTransport(adapter.handle)
    binding = SDKHTTP.from_transport(transport, owned=True)
    monkeypatch.setattr(SDKHTTP, "live", lambda: binding)
    adapter.http = binding
    adapter.provider = adapter.factory(adapter.config)
    return transport


def _install_stop(adapter, position, calls):
    async def stop(_response):
        calls.append(asyncio.current_task().cancel(MARKER))

    hooks = adapter.http.client.event_hooks["response"]
    if position == "before":
        hooks.insert(0, stop)
    else:
        hooks.append(stop)
    return hooks, stop


def _assert_released(adapter):
    assert (
        not adapter.provider.session.replies and not adapter.provider.session.native_ids
    )
    assert not adapter.provider.session.is_busy and not adapter.http.guard.pending
    assert not adapter.http.guard.has_network_failure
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
    state = {"http": len(adapter.requests), "sql": len(rows)}
    state["submits_left"] = bridge.runtime.budget.snapshot().submits_left
    (output / "status-state.json").write_text(json.dumps(state, indent=2) + "\n")


async def _run_stopped_status(adapter, table, output):
    agent, bridge, observation = await game_agent(adapter, table)
    delays = []

    async def wait(milliseconds):
        delays.append(milliseconds)
        await bridge.wait(milliseconds)

    task = asyncio.create_task(
        agent.run_turn(
            bridge.runtime,
            observation,
            DriverPolicy(RetryPolicy(max_attempts=2, backoff_base_ms=17), wait),
        )
    )
    try:
        with pytest.raises(asyncio.CancelledError) as caught:
            await task
        assert caught.value.args == (str(safe_json(MARKER, (KEY,))),)
        assert caught.value.__cause__ is caught.value.__context__ is None
        assert task.cancelled() and task.cancelling() == 1
        assert len(adapter.requests) == 1 and not delays and len(adapter.script) == 1
        _assert_released(adapter)
        _record_cancel(table, agent, bridge, adapter, output)
    finally:
        await _finish_task(task)


@pytest.mark.parametrize("status", STATUSES)
@pytest.mark.parametrize("position", ("before", "after"))
async def check_status_cancel_round(adapter, monkeypatch, status, position, tmp_path):
    transport = None
    if position == "after":
        transport = await _use_factory(adapter, monkeypatch)
    calls = []
    hooks, stop = _install_stop(adapter, position, calls)
    _enqueue_error(adapter, status)
    _enqueue_submit(adapter, "must-not-run-after-error-stop")
    table = Table(tmp_path / "status-cancel.db", secrets=(KEY,))
    try:
        await _run_stopped_status(adapter, table, tmp_path)
        assert calls == [True]
    finally:
        hooks.remove(stop)
        table.close()
        if transport is not None:
            await adapter.provider.aclose()
            assert transport.close_count == 1


@pytest.mark.parametrize("status", STATUSES)
async def check_old_cancel_allows_status_and_explicit_call(adapter, status):
    async def caller():
        owner = asyncio.current_task()
        assert owner.cancel("handled-before-status-attempt")
        with pytest.raises(asyncio.CancelledError):
            await asyncio.sleep(0)
        _enqueue_error(adapter, status)
        expected = RetryableProviderError
        if status == 401:
            expected = SDKError
        with pytest.raises(expected) as caught:
            await adapter.provider.complete(adapter.request())
        assert caught.value.__cause__ is caught.value.__context__ is None
        assert owner.cancelling() == 1
        _assert_released(adapter)
        adapter.enqueue(text="explicit successful next call after ordinary status")
        result = await adapter.provider.complete(adapter.request())
        assert result.usage is not None and owner.cancelling() == 1

    task = asyncio.create_task(caller())
    try:
        await task
        assert not task.cancelled() and len(adapter.requests) == 2
    finally:
        await _finish_task(task)


async def check_status_cancel_does_not_stop_other_binding(adapter):
    entered = asyncio.Event()

    async def stop(_response):
        entered.set()
        assert asyncio.current_task().cancel(MARKER)

    async def observer(response):
        assert response.status_code == 200

    other, binding, transport, _hooks = observed_binding(
        adapter, observer, "before", owned=True
    )
    adapter.http.client.event_hooks["response"].append(stop)
    _enqueue_error(adapter, 401)
    task = asyncio.create_task(adapter.provider.complete(adapter.request()))
    try:
        await entered.wait()
        adapter.enqueue(text="other binding continues")
        assert (await other.complete(adapter.request())).usage is not None
        with pytest.raises(asyncio.CancelledError) as caught:
            await task
        assert caught.value.args == (MARKER,)
        assert caught.value.__cause__ is caught.value.__context__ is None
        assert task.cancelled() and task.cancelling() == 1
        _assert_released(adapter)
        assert binding.guard.cancellation is not adapter.http.guard.cancellation
        assert binding.guard.cancellation.task is None and not binding.guard.pending
        assert len(adapter.requests) == 2
    finally:
        await _finish_task(task)
        await other.aclose()
        assert transport.close_count == 1
