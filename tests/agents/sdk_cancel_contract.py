"""T21 N5：取消后零重试/动作，未取消的真实close IO仍由T20重试。"""

import asyncio
import json
from dataclasses import replace

import httpx2
import pytest
from sdk_cancel_support import CancelCleanupStream, enqueue_stream
from sdk_fixtures import KEY, invocation, reply
from sdk_integration import game_agent
from sdk_local_error_contract import preserve
from sdk_observer_support import observed_binding
from tool_repair_support import raw_storage
from tool_support import Table

from pkddz.agents import DriverPolicy, RetryPolicy, TurnOutcome
from pkddz.store import read_llm_calls

CANCEL_CASES = (
    ("read", httpx2.ReadTimeout, True),
    ("read", httpx2.LocalProtocolError, False),
    ("iterator", httpx2.ReadTimeout, False),
    ("iterator", httpx2.LocalProtocolError, True),
    ("close-wait", httpx2.ReadTimeout, True),
    ("close-wait", httpx2.LocalProtocolError, False),
)
MARKER = "sk-SyntheticCancelCleanupOnly45"


@pytest.mark.parametrize("case", CANCEL_CASES)
async def check_cancel_round(adapter, case, tmp_path):
    phase, failure, owned = case

    async def observer(response):
        await response.aread()

    provider, binding, transport, _hooks = observed_binding(
        adapter, observer, "before", owned=owned
    )
    original = adapter.provider
    adapter.provider = provider
    table = Table(tmp_path / "cancel-cleanup.db", secrets=(KEY,))
    task = None
    try:
        agent, bridge, observation = await game_agent(adapter, table)
        stream = CancelCleanupStream(
            reply(adapter.name, (), text="cancel"), phase, failure
        )
        enqueue_stream(adapter, stream)
        _enqueue_submit(adapter, "must-not-run")
        policy = DriverPolicy(
            RetryPolicy(max_attempts=2, backoff_base_ms=0), bridge.wait
        )
        task = asyncio.create_task(agent.run_turn(bridge.runtime, observation, policy))
        await stream.entered.wait()
        assert task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        _assert_cancelled(task, binding, stream, adapter)
        _record_cancelled(table, agent, bridge, adapter, tmp_path)
    finally:
        await _finish_task(task)
        adapter.provider = original
        table.close()
        await provider.aclose()
        assert transport.close_count == int(owned)
        if not owned:
            await transport.aclose()


def _enqueue_submit(adapter, request_id):
    adapter.enqueue(
        [
            invocation(
                "submit", "submit_action", {"cards": "3", "request_id": request_id}
            )
        ]
    )


def _record_cancelled(table, agent, bridge, adapter, tmp_path):
    rows = read_llm_calls(table.connection, "game")
    _assert_audit(rows, agent, bridge, table)
    preserve(table, rows, adapter, tmp_path)


async def _finish_task(task):
    if task is not None and not task.done():
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task


def _assert_cancelled(task, binding, stream, adapter):
    assert task.cancelled() and task.cancelling() == 1
    assert len(adapter.requests) == stream.starts == stream.finals == stream.closes == 1
    assert not binding.guard.pending and not binding.guard.has_network_failure
    assert binding.guard.cancellation.cleanup_failed
    assert binding.guard.cancellation.task is binding.guard.cancellation.error is None


def _assert_audit(rows, agent, bridge, table):
    assert len(rows) == 1 and not agent.audit.cost_complete
    error = rows[0].response["error"]
    assert error["type"] == "CancelledError" and "platform_failure" not in error
    assert not error["cause"] and not error["context"] and not error["notes"]
    assert MARKER not in json.dumps(rows[0].model_dump(mode="json"))
    assert MARKER.encode() not in raw_storage(
        table
    ) and KEY.encode() not in raw_storage(table)
    assert rows[0].response["accounting"]["exact_cost_usd"] is None
    assert bridge.runtime.budget is table.tools.turn_budget()
    assert bridge.runtime.budget.snapshot().submits_left == 2
    assert not any(
        event.type in ("ActionPlayed", "GameForfeited", "TurnResumed")
        for event in table.engine.state.events
    )


@pytest.mark.parametrize("phase", ["iterator", "close"])
async def check_not_cancelled_io(adapter, phase, tmp_path):
    table = Table(tmp_path / "uncancelled-close.db", secrets=(KEY,))
    try:
        agent, bridge, observation = await game_agent(adapter, table)
        stream = CancelCleanupStream(
            reply(adapter.name, (), text="cleanup"), phase, httpx2.ReadTimeout
        )
        stream.release.set()
        enqueue_stream(adapter, stream)
        _enqueue_submit(adapter, "normal-retry")
        delays = []

        async def wait(milliseconds):
            delays.append(milliseconds)
            await bridge.wait(milliseconds)

        assert (
            await agent.run_turn(
                bridge.runtime,
                observation,
                DriverPolicy(RetryPolicy(max_attempts=2, backoff_base_ms=17), wait),
            )
            == TurnOutcome.ACCEPTED
        )
        rows = read_llm_calls(table.connection, "game")
        assert len(rows) == len(adapter.requests) == 2 and delays == [17]
        assert rows[0].response["error"]["platform_failure"] == "network"
        assert rows[0].response["accounting"]["exact_cost_usd"] is None
        assert not agent.audit.cost_complete
        assert (
            sum(event.type == "ActionPlayed" for event in table.engine.state.events)
            == 1
        )
        preserve(table, rows, adapter, tmp_path)
    finally:
        table.close()


async def check_new_call_after_handled_cancel(adapter):
    stream = CancelCleanupStream(
        reply(adapter.name, (), text="stop"), "read", httpx2.ReadTimeout
    )
    enqueue_stream(adapter, stream)

    async def explicit_calls():
        with pytest.raises(asyncio.CancelledError):
            await adapter.provider.complete(adapter.request())
        assert asyncio.current_task().cancelling() == 1
        assert adapter.http.guard.cancellation.task is None
        adapter.enqueue(text="explicit new invocation after handled cancellation")
        result = await adapter.provider.complete(
            replace(adapter.request(), request_id="new-invocation")
        )
        assert result.usage is not None and asyncio.current_task().cancelling() == 1
        assert not adapter.http.guard.cancellation.cleanup_failed

    task = asyncio.create_task(explicit_calls())
    await stream.entered.wait()
    assert task.cancel()
    await task
    assert not task.cancelled() and len(adapter.requests) == 2
    assert (
        adapter.http.guard.cancellation.task
        is adapter.http.guard.cancellation.error
        is None
    )


async def check_pending_cancel_before_entry(adapter):
    async def pending():
        task = asyncio.current_task()
        assert task.cancel()
        await adapter.provider.complete(adapter.request())

    task = asyncio.create_task(pending())
    with pytest.raises(asyncio.CancelledError):
        await task
    assert task.cancelled() and task.cancelling() == 1 and not adapter.requests
    assert adapter.http.guard.cancellation.task is None
    adapter.enqueue(text="normal next task")
    assert (await adapter.provider.complete(adapter.request())).usage is not None


async def check_instance_isolation(adapter):
    async def observer(response):
        await response.aread()

    other, binding, _transport, _hooks = observed_binding(
        adapter, observer, "before", owned=True
    )
    stream = CancelCleanupStream(
        reply(adapter.name, (), text="cancel-one"), "read", httpx2.ReadTimeout
    )
    enqueue_stream(adapter, stream)
    task = asyncio.create_task(adapter.provider.complete(adapter.request()))
    try:
        await stream.entered.wait()
        adapter.enqueue(text="other instance remains normal")
        result = await other.complete(adapter.request())
        assert result.usage is not None and task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert (
            len(adapter.requests) == 2 and not binding.guard.cancellation.cleanup_failed
        )
        assert binding.guard.cancellation is not adapter.http.guard.cancellation
    finally:
        await _finish_task(task)
        await other.aclose()
