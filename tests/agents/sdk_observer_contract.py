"""T21 N4：合法status/body观察者保留原响应与真实IO归责，不重解释部分流。"""

import asyncio

import httpx2
import pytest
from sdk_fixtures import KEY, invocation, reply
from sdk_integration import game_agent
from sdk_local_error_contract import preserve
from sdk_observer_support import (
    BodyStream,
    CloseFault,
    IteratorStartFault,
    enqueue_body,
    observed_binding,
)
from tool_support import Table

from pkddz.agents import DriverPolicy, RetryableProviderError, RetryPolicy, TurnOutcome
from pkddz.agents.sdk_json import SDKError
from pkddz.store import read_llm_calls

NORMAL_CASES = (
    ("before", "status", False, True),
    ("before", "body", False, False),
    ("before", "body", True, True),
    ("after", "status", False, False),
    ("after", "body", False, True),
    ("after", "body", True, False),
)
FAULT_CASES = (
    ("before", "body", httpx2.ReadTimeout, False),
    ("after", "body", httpx2.ReadTimeout, False),
    ("before", "status", httpx2.ReadTimeout, False),
    ("before", "body", httpx2.ReadTimeout, True),
    ("before", "body", httpx2.LocalProtocolError, True),
    ("before", "body", httpx2.TransportError, True),
)


@pytest.mark.parametrize("case", NORMAL_CASES)
async def check_normal(adapter, case):
    position, view, cached, owned = case
    seen = []

    async def observer(response):
        seen.append(response.status_code)
        if view == "body":
            assert await response.aread() == stream.body

    document = reply(adapter.name, [invocation()], text="中文分块观察")
    stream = BodyStream(document)
    responses = []
    provider, binding, transport, hooks = observed_binding(
        adapter, observer, position, owned=owned
    )
    try:
        enqueue_body(adapter, stream, responses, cached=cached)
        result = await provider.complete(adapter.request())
        assert result.usage is not None and result.calls[0].name == "get_rules"
        assert result.raw["_http_response"] == document
        assert len(adapter.requests) == len(responses) == len(seen) == 1
        assert responses[0].content == stream.body and responses[0].is_closed
        assert stream.iterations == stream.generator_closes == stream.closes == 1
        assert not binding.guard.pending and not binding.guard.has_network_failure
        await provider.aclose()
        assert binding.client.is_closed and transport.close_count == int(owned)
        expected = []
        if position == "before":
            expected = [observer]
        assert hooks == {"response": expected}
    finally:
        await provider.aclose()
        if not owned:
            await transport.aclose()


@pytest.mark.parametrize("case", FAULT_CASES)
async def check_real_fault(adapter, case, tmp_path):
    position, view, failure, partial = case

    async def observer(response):
        assert response.status_code == 200
        if view == "body":
            await response.aread()

    provider, binding, transport, _hooks = observed_binding(
        adapter, observer, position, owned=True
    )
    table = Table(tmp_path / "observer-io.db", secrets=(KEY,))
    original = adapter.provider
    adapter.provider = provider
    try:
        agent, bridge, observation = await game_agent(adapter, table)
        stream = BodyStream(
            reply(adapter.name, (), text="partial"), failure=failure, partial=partial
        )
        enqueue_body(adapter, stream, [])
        adapter.enqueue(
            [
                invocation(
                    "submit", "submit_action", {"cards": "3", "request_id": "observer"}
                )
            ]
        )
        await _run_fault(agent, bridge, observation, failure)
        rows = read_llm_calls(table.connection, "game")
        _assert_fault(rows, adapter, binding, stream, failure)
        assert not agent.audit.cost_complete and not binding.guard.pending
        preserve(table, rows, adapter, tmp_path)
    finally:
        adapter.provider = original
        table.close()
        await provider.aclose()
        assert transport.close_count == 1


def _assert_fault(rows, adapter, binding, stream, failure):
    expected = 1
    if failure is httpx2.ReadTimeout:
        expected = 2
        assert rows[0].response["error"]["platform_failure"] == "network"
        assert rows[1].response["accounting"]["complete"]
    else:
        assert "platform_failure" not in rows[0].response["error"]
    assert len(rows) == len(adapter.requests) == expected
    assert rows[0].response["accounting"]["exact_cost_usd"] is None
    assert not binding.guard.has_network_failure
    assert stream.generator_closes == stream.closes == 1


async def _run_fault(agent, bridge, observation, failure):
    delays = []

    async def wait(milliseconds):
        delays.append(milliseconds)
        await bridge.wait(milliseconds)

    policy = DriverPolicy(RetryPolicy(max_attempts=2, backoff_base_ms=17), wait)
    if failure is httpx2.ReadTimeout:
        assert (
            await agent.run_turn(bridge.runtime, observation, policy)
            == TurnOutcome.ACCEPTED
        )
        assert delays == [17]
        assert (
            sum(
                event.type == "TurnResumed"
                for event in bridge.table.engine.state.events
            )
            == 1
        )
        assert (
            sum(
                event.type == "ActionPlayed"
                for event in bridge.table.engine.state.events
            )
            == 1
        )
    else:
        with pytest.raises(SDKError):
            await agent.run_turn(bridge.runtime, observation, policy)
        assert delays == [] and bridge.runtime.budget.snapshot().submits_left == 2
        assert not any(
            event.type in ("ActionPlayed", "TurnResumed", "GameForfeited")
            for event in bridge.table.engine.state.events
        )


@pytest.mark.parametrize("position", ["before", "after"])
@pytest.mark.parametrize("owned", [False, True])
async def check_cancel(adapter, position, owned):
    async def observer(response):
        await response.aread()

    provider, binding, transport, _hooks = observed_binding(
        adapter, observer, position, owned=owned
    )
    stream = BodyStream(reply(adapter.name, (), text="blocked"), block=True)
    enqueue_body(adapter, stream, [])
    task = asyncio.create_task(provider.complete(adapter.request()))
    try:
        await stream.entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert len(adapter.requests) == 1 and not binding.guard.pending
        assert not binding.guard.has_network_failure
        assert stream.generator_closes == stream.closes == 1
        adapter.enqueue(text="恢复后正常读取")
        assert (await provider.complete(adapter.request())).usage is not None
        await provider.aclose()
        assert binding.client.is_closed and transport.close_count == int(owned)
    finally:
        if not task.done():
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        await provider.aclose()
        if not owned:
            await transport.aclose()


async def check_partial_close(adapter):
    observed = []

    async def observer(response):
        iterator = response.aiter_raw()
        try:
            observed.append(await anext(iterator))
        finally:
            await iterator.aclose()

    provider, binding, _transport, _hooks = observed_binding(
        adapter, observer, "before", owned=True
    )
    stream = BodyStream(reply(adapter.name, (), text="one-shot"))
    responses = []
    enqueue_body(adapter, stream, responses)
    try:
        with pytest.raises(SDKError):
            await provider.complete(adapter.request())
        assert observed == [stream.body[:7]] and responses[0].is_closed
        assert stream.generator_closes == stream.closes == 1
        assert len(adapter.requests) == 1 and not binding.guard.pending
        assert not binding.guard.has_network_failure
    finally:
        await provider.aclose()


async def check_iterator_entry(adapter):
    async def observer(response):
        await response.aread()

    provider, binding, _transport, _hooks = observed_binding(
        adapter, observer, "before", owned=True
    )
    stream = IteratorStartFault()
    enqueue_body(adapter, stream, [])
    try:
        with pytest.raises(RetryableProviderError) as caught:
            await provider.complete(adapter.request())
        assert caught.value.kind.value == "network"
        assert len(adapter.requests) == stream.closes == 1
        assert not binding.guard.pending
    finally:
        await provider.aclose()


async def check_stream_close_error(adapter):
    async def observer(response):
        await response.aread()

    provider, binding, _transport, _hooks = observed_binding(
        adapter, observer, "before", owned=True
    )
    stream = CloseFault(reply(adapter.name, (), text="closing"))
    enqueue_body(adapter, stream, [])
    try:
        with pytest.raises(RetryableProviderError) as caught:
            await provider.complete(adapter.request())
        assert caught.value.kind.value == "network"
        assert len(adapter.requests) == stream.generator_closes == stream.closes == 1
        assert not binding.guard.pending
    finally:
        await provider.aclose()
