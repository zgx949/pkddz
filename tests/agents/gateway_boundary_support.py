"""Bounded gateway response fixtures; all credentials and HTTP are synthetic."""

import asyncio
import json

import httpx2
from tests.agents.gateway_support import KEY, reply

PROTOCOLS = ("responses", "messages", "generateContent")


def native_bytes(protocol, *, size=None):
    """Return a valid native tool response, optionally padded to an exact size."""
    raw = reply(protocol)
    raw["padding"] = ""
    body = json.dumps(raw).encode()
    if size is not None:
        raw["padding"] = "x" * (size - len(body))
        body = json.dumps(raw).encode()
        assert len(body) == size
    return body


class BoundaryStream(httpx2.AsyncByteStream):
    """Track delivery and closing, with deterministic fault/cancellation gates."""

    def __init__(self, body):
        """Configure behavior explicitly after construction, without timers."""
        self.chunks = [body]
        self.delivered = 0
        self.closes = 0
        self.read_error = None
        self.finally_error = None
        self.close_error = None
        self.is_read_blocked = False
        self.is_close_blocked = False
        self.ignores_close_cancel = False
        self.read_started = asyncio.Event()
        self.close_started = asyncio.Event()
        self.read_release = asyncio.Event()
        self.close_release = asyncio.Event()
        self.close_task = None

    async def __aiter__(self):
        """Only delivery advances the counter; faults may follow a valid tool body."""
        self.read_started.set()
        try:
            if self.is_read_blocked:
                await self.read_release.wait()
            for chunk in self.chunks:
                self.delivered += len(chunk)
                yield chunk
            if self.read_error is not None:
                raise self.read_error("read " + KEY)
        finally:
            if self.finally_error is not None:
                raise self.finally_error("finally " + KEY)

    async def aclose(self):
        """Track exactly one raw close, including an uncooperative cancellation."""
        self.closes += 1
        self.close_task = asyncio.current_task()
        self.close_started.set()
        if self.is_close_blocked:
            await self._close_gate()
        if self.close_error is not None:
            raise self.close_error("close " + KEY)

    async def _close_gate(self):
        try:
            await self.close_release.wait()
        except asyncio.CancelledError:
            if not self.ignores_close_cancel:
                raise
            await self.close_release.wait()


def bind_stream(adapter, stream, headers=None):
    """Send the native response through the actual SDKHTTP MockTransport path."""

    async def handle(request):
        assert request.headers["accept-encoding"] == "identity"
        return httpx2.Response(200, stream=stream, headers=headers, request=request)

    adapter.script.append(handle)


def assert_private(error):
    """No ordinary public failure retains the synthetic secret or exception chain."""
    assert KEY not in str(error)
    assert KEY not in repr(error)
    assert error.__cause__ is None
    assert error.__context__ is None
