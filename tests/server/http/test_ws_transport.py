import asyncio

import pytest
from tests.server.director.referee_fault_support import Frames, asgi_socket

from pkddz.server.http.ws import Role, SyncHub, SyncIdentity
from pkddz.server.http.ws_transport import SocketSender


class Backpressure:
    """ASGI 数据和关闭都可背压/报错；保留真实 WebSocket 状态机。"""

    def __init__(self, mode):
        """创建确定性门控，不靠真实网络填满内核缓冲。"""
        self.mode = mode
        self.never = asyncio.Event()
        self.closing = asyncio.Event()
        self.closed = asyncio.Event()

    async def send(self, frame):
        """握手成功，数据持续背压，close 根据注入模式处理。"""
        if frame["type"] == "websocket.accept":
            return
        if frame["type"] == "websocket.send":
            await self._wait()
            return
        self.closing.set()
        try:
            await self._close()
        finally:
            self.closed.set()

    async def _close(self):
        if self.mode == "error":
            raise OSError("synthetic transport error")
        if self.mode == "cancel":
            raise asyncio.CancelledError
        await self._wait()

    async def _wait(self):
        try:
            await self.never.wait()
        except asyncio.CancelledError:
            if self.mode != "stubborn":
                raise
            await self.never.wait()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["blocked", "error", "cancel", "stubborn"])
async def test_send_and_close_backpressure_cannot_block_healthy_members_or_lifecycle(
    monkeypatch, mode
):
    monkeypatch.setattr("pkddz.server.http.ws_transport._SEND_TIMEOUT", 0.01)
    monkeypatch.setattr("pkddz.server.http.ws_transport._CLOSE_TIMEOUT", 0.01)
    hub = SyncHub()
    transport, healthy = Backpressure(mode), Frames()
    bad, good = asgi_socket(transport.send), asgi_socket(healthy.send)
    await hub.join(bad, SyncIdentity(Role.STAGE))
    await hub.join(good, SyncIdentity(Role.STAGE))
    message = {"type": "camera_override", "camera": None}
    await asyncio.wait_for(hub.broadcast(message), 0.5)
    assert healthy.messages == [message] and hub.connection_count == 1
    replacement = asgi_socket(Frames().send)
    await asyncio.wait_for(hub.join(replacement, SyncIdentity(Role.STAGE)), 0.2)
    await asyncio.wait_for(hub.leave(replacement), 0.2)
    await asyncio.wait_for(hub.leave(good), 0.2)
    await asyncio.wait_for(asyncio.gather(*hub._sender._closing), 0.2)
    transport.never.set()
    await asyncio.wait_for(transport.closed.wait(), 0.2)
    assert hub.connection_count == 0
    assert any(failure.close is not None for failure in hub._sender.failures)


@pytest.mark.asyncio
async def test_close_fault_diagnostics_preserve_original_send_error(monkeypatch):
    monkeypatch.setattr("pkddz.server.http.ws_transport._CLOSE_TIMEOUT", 0.01)
    original = RuntimeError("original send failure")
    closing = asyncio.Event()

    async def failed_transport(frame):
        if frame["type"] == "websocket.send":
            raise original
        if frame["type"] == "websocket.close":
            closing.set()
            raise asyncio.CancelledError

    socket = asgi_socket(failed_transport)
    await socket.accept()
    sender = SocketSender()
    assert await sender.send(socket, {}) is False
    await asyncio.wait_for(closing.wait(), 0.2)
    # 一个正常 send 让 close task 的结果消费完成，不引入 sleep。
    healthy = asgi_socket(Frames().send)
    await healthy.accept()
    assert await sender.send(healthy, {}) is True
    await asyncio.wait_for(asyncio.gather(*sender._closing), 0.2)
    assert sender.failures[0].send is original
    assert isinstance(sender.failures[-1].close, asyncio.CancelledError)
    assert sender.failures[-1].send is original
