import asyncio

import pytest
from test_referee_publication import commit, tool_event
from tests.server.director.referee_fault_support import Frames, asgi_socket
from tests.server.director.referee_support import harness

from pkddz.server.app import create_app
from pkddz.server.http.ws import Role, SyncHub, SyncIdentity
from pkddz.server.http.ws_transport import SocketSender


class SelfCancelling:
    """数据子任务自行取消，可同时让 close 失败，不取消调用者。"""

    def __init__(self, close_error):
        """记录关闭模式与调用次数。"""
        self.close_error = close_error
        self.data_calls = 0

    async def send(self, message):
        """只在数据帧自行取消。"""
        if message["type"] == "websocket.send":
            self.data_calls += 1
            raise asyncio.CancelledError("synthetic private cancellation")
        if message["type"] == "websocket.close" and self.close_error:
            raise OSError("synthetic private close")


async def register(hub, send, role):
    socket = asgi_socket(send)
    await hub.join(socket, SyncIdentity(role))
    return socket


@pytest.mark.asyncio
@pytest.mark.parametrize("close_error", [False, True])
async def test_cancelled_send_keeps_all_healthy_event_recipients_exactly_once(
    tmp_path, close_error, caplog
):
    setup = harness(tmp_path)
    hub = create_app(setup.config).state.sync_hub
    first, last, bad = Frames(), Frames(), SelfCancelling(close_error)
    await register(hub, first.send, Role.DIRECTOR)
    await register(hub, bad.send, Role.DIRECTOR)
    await register(hub, last.send, Role.DIRECTOR)
    third, fourth = tool_event(3), tool_event(4)
    commit(setup.config.referee.database, [third, fourth])
    await hub.publish_event(third)
    await hub.publish_event(third)
    await hub.publish_event(fourth)
    await asyncio.wait_for(asyncio.gather(*hub._sender._closing), 0.2)
    assert first.messages == last.messages
    assert [message["event"]["seq"] for message in first.messages] == [3, 4]
    assert bad.data_calls == 1 and hub.connection_count == 2
    assert isinstance(hub._sender.failures[0].send.__cause__, asyncio.CancelledError)
    assert "synthetic private" not in caplog.text


@pytest.mark.asyncio
async def test_same_child_cancel_path_for_control_broadcast():
    hub = SyncHub()
    first, last, bad = Frames(), Frames(), SelfCancelling(close_error=True)
    await register(hub, first.send, Role.STAGE)
    await register(hub, bad.send, Role.STAGE)
    await register(hub, last.send, Role.STAGE)
    message = {"type": "camera_override", "camera": None}
    await hub.broadcast(message)
    await hub.broadcast({"type": "load", "game_id": "g_test", "timeline_rev": 2})
    await asyncio.gather(*hub._sender._closing)
    assert first.messages == last.messages and len(first.messages) == 2
    assert bad.data_calls == 1


@pytest.mark.asyncio
async def test_direct_sender_parent_cancel_is_not_reported_as_child_failure():
    entered, stopped, never = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def blocked(message):
        if message["type"] == "websocket.send":
            entered.set()
            try:
                await never.wait()
            finally:
                stopped.set()

    socket = asgi_socket(blocked)
    await socket.accept()
    sender = SocketSender()
    sending = asyncio.create_task(sender.send(socket, {}))
    await entered.wait()
    sending.cancel()
    with pytest.raises(asyncio.CancelledError):
        await sending
    await asyncio.wait_for(stopped.wait(), 0.2)
    assert not sender.failures and not sender._closing


@pytest.mark.asyncio
async def test_parent_cancel_interleaves_child_cancel_and_later_commit(tmp_path):
    setup = harness(tmp_path)
    hub = create_app(setup.config).state.sync_hub
    entered, release = asyncio.Event(), asyncio.Event()
    first, last = Frames(), Frames()

    async def cancel_after_gate(message):
        if message["type"] == "websocket.send":
            entered.set()
            await release.wait()
            raise asyncio.CancelledError

    await register(hub, first.send, Role.DIRECTOR)
    await register(hub, cancel_after_gate, Role.DIRECTOR)
    await register(hub, last.send, Role.DIRECTOR)
    third, fourth = tool_event(3), tool_event(4)
    commit(setup.config.referee.database, [third, fourth])
    task = asyncio.create_task(hub.publish_event(third))
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    release.set()
    await asyncio.wait_for(hub.publish_event(fourth), 0.5)
    await hub.publish_event(third)
    assert first.messages == last.messages
    assert [message["event"]["seq"] for message in first.messages] == [3, 4]


@pytest.mark.asyncio
async def test_timeout_and_late_child_cancel_do_not_reclassify_or_duplicate(
    tmp_path, monkeypatch
):
    monkeypatch.setattr("pkddz.server.http.ws_transport._SEND_TIMEOUT", 0.01)
    setup = harness(tmp_path)
    hub = create_app(setup.config).state.sync_hub
    first, last, never = Frames(), Frames(), asyncio.Event()

    async def late_cancel(message):
        if message["type"] == "websocket.send":
            try:
                await never.wait()
            except asyncio.CancelledError:
                raise asyncio.CancelledError("private late cancellation") from None
        if message["type"] == "websocket.close":
            raise OSError("private close failure")

    await register(hub, first.send, Role.DIRECTOR)
    await register(hub, late_cancel, Role.DIRECTOR)
    await register(hub, last.send, Role.DIRECTOR)
    candidate = tool_event(3)
    commit(setup.config.referee.database, [candidate])
    await hub.publish_event(candidate)
    await hub.publish_event(candidate)
    await asyncio.gather(*hub._sender._closing)
    assert first.messages == last.messages and len(first.messages) == 1
    assert isinstance(hub._sender.failures[0].send, TimeoutError)


@pytest.mark.asyncio
async def test_previously_handled_parent_cancel_does_not_hide_new_child_failure():
    async def send_after_handled_cancel():
        current = asyncio.current_task()
        current.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.Event().wait()
        bad = SelfCancelling(close_error=False)
        socket = asgi_socket(bad.send)
        await socket.accept()
        sender = SocketSender()
        assert await sender.send(socket, {}) is False
        await asyncio.gather(*sender._closing)
        assert len(sender.failures) == 1

    await asyncio.wait_for(asyncio.create_task(send_after_handled_cancel()), 0.5)
