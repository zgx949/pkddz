"""Internal timeout cancellation stays internal through ordinary cleanup wrappers."""

import asyncio

import anyio
import httpx2
import pytest
from tests.agents.gateway_boundary_support import PROTOCOLS, assert_private
from tests.agents.gateway_support import KEY, GatewayAdapter

from pkddz.agents import RetryableProviderError, gateway_io
from pkddz.agents.sdk_json import SDKError


class _TimeoutStream(httpx2.AsyncByteStream):
    def __init__(self, place):
        self.place = place
        self.closes = 0

    async def __aiter__(self):
        try:
            try:
                with anyio.fail_after(0):
                    await asyncio.Event().wait()
            except TimeoutError as caught:
                assert asyncio.current_task().cancelling() == 0
                raise httpx2.ReadTimeout("timeout " + KEY) from caught
        finally:
            if self.place == "finally":
                raise RuntimeError("cleanup " + KEY)
        yield b""

    async def aclose(self):
        self.closes += 1
        if self.place == "close":
            raise RuntimeError("close " + KEY)


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("place", ["finally", "close"])
async def test_internal_timeout_survives_cleanup_as_private_failure(protocol, place):
    adapter = GatewayAdapter(protocol)
    stream = _TimeoutStream(place)

    async def respond(request):
        return httpx2.Response(200, stream=stream, request=request)

    adapter.script.append(respond)
    try:
        with pytest.raises((SDKError, RetryableProviderError)) as caught:
            await adapter.provider.complete(adapter.request())
        assert asyncio.current_task().cancelling() == 0
        assert_private(caught.value)
        assert len(adapter.requests) == 1 and stream.closes == 1
    finally:
        await adapter.provider.aclose()


def _wrap(leaf, wrappers):
    current = leaf
    for wrapper in wrappers:
        outer = wrapper("wrapped " + KEY)
        outer.__context__ = current
        current = outer
    return current


@pytest.mark.parametrize(
    ("wrappers", "is_internal"),
    [
        ((RuntimeError,), False),
        ((RuntimeError, RuntimeError), False),
        ((httpx2.ReadTimeout,), True),
        ((httpx2.ReadTimeout, RuntimeError), True),
        ((RuntimeError, httpx2.ReadTimeout), True),
        ((httpx2.ReadTimeout, RuntimeError, RuntimeError), True),
    ],
)
async def test_raw_and_transport_cancellation_with_ordinary_wrappers(
    wrappers, is_internal
):
    # Preserve the original signal object; secrets belong to ordinary wrappers.
    leaf = asyncio.CancelledError("system signal")
    root = _wrap(leaf, wrappers)
    expected = asyncio.CancelledError
    if is_internal:
        expected = SDKError

    async def operation():
        raise root

    with pytest.raises(expected) as caught:
        await gateway_io.public_boundary(operation())
    assert_private(caught.value)
    if not is_internal:
        assert caught.value is leaf


def test_cancel_before_a_deeper_transport_error_is_not_blanket_ignored():
    transport = httpx2.ReadTimeout("older timeout " + KEY)
    leaf = _wrap(transport, (asyncio.CancelledError,))
    root = _wrap(leaf, (RuntimeError,))
    assert gateway_io.system_signal(root) is leaf


@pytest.mark.parametrize("signal", [KeyboardInterrupt, SystemExit])
@pytest.mark.parametrize("depth", [1, 4096])
@pytest.mark.parametrize("cycle", [False, True])
async def test_system_signal_below_internal_timeout_and_cleanup_is_preserved(
    signal, depth, cycle
):
    leaf = signal("system signal")
    root = _wrap(leaf, (asyncio.CancelledError, httpx2.ReadTimeout))
    root = _wrap(root, (RuntimeError,) * depth)
    if cycle:
        leaf.__context__ = root

    async def operation():
        raise root

    with pytest.raises(signal) as caught:
        await gateway_io.public_boundary(operation())
    assert caught.value is leaf
    assert_private(caught.value)


def test_internal_cancel_cycle_terminates_without_restoring_scope_cancel():
    leaf = asyncio.CancelledError("internal " + KEY)
    root = _wrap(leaf, (httpx2.ReadTimeout, RuntimeError))
    leaf.__context__ = root
    assert gateway_io.system_signal(root) is None
