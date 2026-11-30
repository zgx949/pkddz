"""Native gateway-only local failures, cancellation and streaming resource limits."""

import asyncio

import anyio
import httpx2
import pytest
from tests.agents.gateway_boundary_support import (
    PROTOCOLS,
    BoundaryStream,
    assert_private,
    bind_stream,
    native_bytes,
)
from tests.agents.gateway_support import KEY, GatewayAdapter

from pkddz.agents import RetryableProviderError, gateway_io, gateway_stream
from pkddz.agents.sdk_json import SDKError


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("place", ["request", "response", "read", "close", "finally"])
async def test_local_fault_has_no_public_secret_or_executable_tool(protocol, place):
    adapter = GatewayAdapter(protocol)
    stream = BoundaryStream(native_bytes(protocol))
    bind_stream(adapter, stream)

    async def poison(_item):
        raise RuntimeError("local " + KEY)

    if place in ("request", "response"):
        adapter.http.client.event_hooks[place].append(poison)
    else:
        setattr(stream, place + "_error", RuntimeError)
    try:
        with pytest.raises(SDKError) as caught:
            await adapter.provider.complete(adapter.request())
        assert_private(caught.value)
        assert len(adapter.requests) == int(place != "request")
        assert not adapter.http.guard.pending
        if place != "request":
            assert stream.closes == 1
    finally:
        await adapter.provider.aclose()


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("failure", [RuntimeError, httpx2.ReadTimeout])
async def test_real_task_cancel_wins_over_finally_and_close_faults(protocol, failure):
    adapter = GatewayAdapter(protocol)
    stream = BoundaryStream(native_bytes(protocol))
    stream.is_read_blocked = True
    stream.finally_error = failure
    stream.close_error = failure
    bind_stream(adapter, stream)
    task = asyncio.create_task(adapter.provider.complete(adapter.request()))
    try:
        await stream.read_started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError) as caught:
            await task
        assert_private(caught.value)
        assert task.cancelled() and stream.closes == 1
        assert len(adapter.requests) == 1
    finally:
        await adapter.provider.aclose()


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize(
    "header", [{}, {"content-length": "1"}, {"transfer-encoding": "chunked"}]
)
async def test_actual_stream_limit_precedes_capture_and_tool_parsing(protocol, header):
    adapter = GatewayAdapter(protocol)
    limit = gateway_stream.MAX_RESPONSE_BYTES
    stream = BoundaryStream(native_bytes(protocol, size=limit + 1))
    stream.chunks = [stream.chunks[0][:limit], stream.chunks[0][limit:], b"unread"]
    bind_stream(adapter, stream, header)
    try:
        response = await adapter.provider.complete(adapter.request())
        assert not response.calls and response.usage is None
        assert adapter.http.capture.response == {}
        assert stream.delivered == limit + 1 and stream.closes == 1
        assert len(adapter.requests) == 1
    finally:
        await adapter.provider.aclose()


@pytest.mark.parametrize("protocol", PROTOCOLS)
async def test_exact_limit_is_valid_with_chunked_delivery(protocol):
    adapter = GatewayAdapter(protocol)
    limit = gateway_stream.MAX_RESPONSE_BYTES
    body = native_bytes(protocol, size=limit)
    stream = BoundaryStream(body)
    stream.chunks = [body[:128], body[128:]]
    bind_stream(adapter, stream, {"content-length": "1"})
    try:
        response = await adapter.provider.complete(adapter.request())
        assert response.calls and response.usage is not None
        assert stream.delivered == limit and stream.closes == 1
    finally:
        await adapter.provider.aclose()


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("variant", ["compressed", "buffered"])
async def test_unsupported_encoding_and_prebuffered_oversize_are_not_tools(
    protocol, variant
):
    adapter = GatewayAdapter(protocol)
    stream = BoundaryStream(native_bytes(protocol))
    if variant == "compressed":
        bind_stream(adapter, stream, {"content-encoding": "gzip"})
    else:
        body = native_bytes(protocol, size=gateway_stream.MAX_RESPONSE_BYTES + 1)

        async def handle(request):
            return httpx2.Response(200, content=body, request=request)

        adapter.script.append(handle)
    try:
        response = await adapter.provider.complete(adapter.request())
        assert not response.calls and response.usage is None
        assert adapter.http.capture.response == {}
        assert stream.delivered == 0
    finally:
        await adapter.provider.aclose()


@pytest.mark.parametrize("protocol", PROTOCOLS)
async def test_read_timeout_remains_fixed_network_failure_with_one_closed_response(
    protocol,
):
    adapter = GatewayAdapter(protocol)
    stream = BoundaryStream(native_bytes(protocol))
    stream.read_error = httpx2.ReadTimeout
    bind_stream(adapter, stream)
    try:
        with pytest.raises(RetryableProviderError) as caught:
            await adapter.provider.complete(adapter.request())
        assert_private(caught.value)
        assert stream.closes == 1 and len(adapter.requests) == 1
    finally:
        await adapter.provider.aclose()


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("cancel", [False, True])
async def test_close_deadline_and_true_cancel_do_not_wait_for_stubborn_cleanup(
    protocol, cancel, monkeypatch, caplog
):
    # Zero drives the configured close/drain deadline deterministically, without sleep.
    monkeypatch.setattr(gateway_io, "CLOSE_SECONDS", 0)
    monkeypatch.setattr(gateway_stream, "CLOSE_SECONDS", 0)
    adapter = GatewayAdapter(protocol)
    stream = BoundaryStream(native_bytes(protocol))
    stream.is_close_blocked = True
    stream.ignores_close_cancel = True
    stream.close_error = RuntimeError
    bind_stream(adapter, stream)
    task = asyncio.create_task(adapter.provider.complete(adapter.request()))
    try:
        await stream.close_started.wait()
        expected = SDKError
        if cancel:
            task.cancel()
            expected = asyncio.CancelledError
        with pytest.raises(expected) as caught:
            await asyncio.wait_for(task, 2)
        assert_private(caught.value)
        assert stream.closes == 1 and len(adapter.requests) == 1
        with pytest.raises(SDKError):
            await adapter.provider.complete(adapter.request())
        assert len(adapter.requests) == 1
    finally:
        stream.close_release.set()
        if stream.close_task is not None:
            await asyncio.gather(stream.close_task, return_exceptions=True)
        await adapter.provider.aclose()
    assert KEY not in caplog.text


@pytest.mark.parametrize("signal", [KeyboardInterrupt, SystemExit])
async def test_system_signals_are_not_converted_to_local_failure(signal):
    async def interrupted():
        try:
            raise signal("system signal")
        finally:
            raise RuntimeError("masked " + KEY)

    with pytest.raises(signal) as caught:
        await gateway_io.public_boundary(interrupted())
    assert_private(caught.value)


@pytest.mark.parametrize("protocol", PROTOCOLS)
async def test_cancel_during_fault_cleanup_drops_the_original_secret_context(protocol):
    adapter = GatewayAdapter(protocol)
    stream = BoundaryStream(native_bytes(protocol))
    stream.read_error = RuntimeError
    stream.is_close_blocked = True
    bind_stream(adapter, stream)
    task = asyncio.create_task(adapter.provider.complete(adapter.request()))
    try:
        await stream.close_started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError) as caught:
            await task
        assert_private(caught.value)
        assert stream.closes == 1 and len(adapter.requests) == 1
    finally:
        await adapter.provider.aclose()


def _context_chain(leaf, depth):
    current = leaf
    for _index in range(depth):
        outer = RuntimeError("masked " + KEY)
        outer.__context__ = current
        current = outer
    return current


@pytest.mark.parametrize(
    "signal", [KeyboardInterrupt, SystemExit, asyncio.CancelledError]
)
@pytest.mark.parametrize("depth", [32, 4096])
@pytest.mark.parametrize("cycle", [False, True])
async def test_deep_context_preserves_exact_signal_even_with_cycle(
    signal, depth, cycle
):
    leaf = signal("system signal")
    root = _context_chain(leaf, depth)
    if cycle:
        leaf.__context__ = root

    async def operation():
        raise root

    with pytest.raises(signal) as caught:
        await gateway_io.public_boundary(operation())
    assert caught.value is leaf
    assert_private(caught.value)


@pytest.mark.parametrize("depth", [1, 4096])
@pytest.mark.parametrize("cycle", [False, True])
async def test_deep_ordinary_context_is_fixed_private_error_and_cycle_terminates(
    depth, cycle
):
    leaf = RuntimeError("private " + KEY)
    root = _context_chain(leaf, depth)
    if cycle:
        leaf.__context__ = root

    async def operation():
        raise root

    with pytest.raises(SDKError) as caught:
        await gateway_io.public_boundary(operation())
    assert_private(caught.value)


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("signal", [None, KeyboardInterrupt, SystemExit])
@pytest.mark.parametrize("cycle", [False, True])
async def test_native_response_hook_deep_or_cyclic_failure_never_completes_tools(
    protocol, signal, cycle
):
    adapter = GatewayAdapter(protocol)
    stream = BoundaryStream(native_bytes(protocol))
    bind_stream(adapter, stream)
    leaf = RuntimeError("private " + KEY)
    expected = SDKError
    if signal is not None:
        leaf = signal("system signal")
        expected = signal
    root = _context_chain(leaf, 4096)
    if cycle:
        leaf.__context__ = root

    async def poison(_response):
        raise root

    adapter.http.client.event_hooks["response"].append(poison)
    try:
        with pytest.raises(expected) as caught:
            await adapter.provider.complete(adapter.request())
        assert_private(caught.value)
        assert len(adapter.requests) == 1 and stream.closes == 1
    finally:
        await adapter.provider.aclose()


@pytest.mark.parametrize("protocol", PROTOCOLS)
async def test_anyio_read_timeout_context_is_network_failure_not_player_cancel(
    protocol,
):
    adapter = GatewayAdapter(protocol)
    baseline = asyncio.current_task().cancelling()

    async def timeout(_request):
        try:
            with anyio.fail_after(0):
                await asyncio.Event().wait()
        except TimeoutError as caught:
            assert asyncio.current_task().cancelling() == baseline
            raise httpx2.ReadTimeout("timeout " + KEY) from caught

    adapter.script.append(timeout)
    try:
        with pytest.raises(RetryableProviderError) as caught:
            await adapter.provider.complete(adapter.request())
        assert caught.value.kind.value == "network"
        assert_private(caught.value)
        assert len(adapter.requests) == 1
    finally:
        await adapter.provider.aclose()


@pytest.mark.parametrize("protocol", PROTOCOLS)
async def test_gateway_http_wait_is_explicit_finite_and_not_default_five_seconds(
    protocol,
):
    adapter = GatewayAdapter(protocol)
    stream = BoundaryStream(native_bytes(protocol))
    bind_stream(adapter, stream)
    try:
        result = await adapter.provider.complete(adapter.request())
        assert result.calls
        assert adapter.requests[0].extensions["timeout"] == {
            "connect": 10.0,
            "read": 60.0,
            "write": 10.0,
            "pool": 10.0,
        }
    finally:
        await adapter.provider.aclose()


@pytest.mark.parametrize("protocol", PROTOCOLS)
async def test_real_cancel_during_header_read_wins_over_timeout_cleanup(protocol):
    adapter = GatewayAdapter(protocol)
    entered = asyncio.Event()

    async def reading(_request):
        try:
            entered.set()
            with anyio.fail_after(60):
                await asyncio.Event().wait()
        finally:
            raise httpx2.ReadTimeout("cleanup " + KEY)

    adapter.script.append(reading)
    task = asyncio.create_task(adapter.provider.complete(adapter.request()))
    try:
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError) as caught:
            await task
        assert_private(caught.value)
        assert task.cancelled() and len(adapter.requests) == 1
    finally:
        await adapter.provider.aclose()


@pytest.mark.parametrize("signal", [KeyboardInterrupt, SystemExit])
def test_transport_timeout_internal_cancel_does_not_hide_deeper_system_signal(signal):
    leaf = signal("system signal")
    internal = asyncio.CancelledError("internal timeout")
    internal.__context__ = leaf
    timeout = httpx2.ReadTimeout("timeout " + KEY)
    timeout.__context__ = internal
    assert gateway_io.system_signal(timeout) is leaf
