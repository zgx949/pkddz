"""B1 关闭准入与可取消/并发收尾；真实 app hub 和 ASGI 导演通知。"""

import asyncio
import sqlite3

import pytest
from tests.server.director.referee_fault_support import Frames, asgi_socket
from tests.server.runtime.runtime_support import RuntimeHarness
from tests.tournament.test_existing_database import lease_process

from pkddz.engine import GameBoundaryError, Seat
from pkddz.server.http.ws import Role, SyncIdentity
from pkddz.store import read_events
from pkddz.tournament import open_existing_track_database


class PendingFrame(Frames):
    """只门控真实 ASGI send 的时点，释放后仍经过原帧收集/真实 WebSocket。"""

    def __init__(self):
        """建立独立事件，不依赖真实时钟或替换生产函数。"""
        super().__init__()
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def send(self, frame):
        """数据帧等显式放行；握手与父类发送路径保留。"""
        if frame["type"] == "websocket.send":
            self.entered.set()
            await self.release.wait()
        await super().send(frame)


@pytest.fixture
async def pending(tmp_path):
    instance = RuntimeHarness(tmp_path, extra_game=True)
    frames = PendingFrame()
    socket = asgi_socket(frames.send)
    await instance.app.state.sync_hub.join(socket, SyncIdentity(Role.DIRECTOR))
    try:
        yield instance, frames
    finally:
        frames.release.set()
        await instance.registry.close()
        await instance.app.state.sync_hub.leave(socket)


async def start_close(registry):
    entered = asyncio.Event()

    async def close():
        entered.set()
        await registry.close()

    task = asyncio.create_task(close())
    await entered.wait()
    return task


def assert_admission_closed(instance):
    registry = instance.registry
    with pytest.raises(GameBoundaryError, match="关闭"):
        registry.game("other")
    with pytest.raises(GameBoundaryError, match="关闭"):
        registry.game("game")
    with pytest.raises(GameBoundaryError, match="关闭"):
        registry.session("other", Seat.LANDLORD)
    with pytest.raises(GameBoundaryError, match="关闭"):
        registry.session("game", Seat.LANDLORD)
    with pytest.raises(GameBoundaryError, match="关闭"):
        registry.bind_hub(instance.app.state.sync_hub)


async def assert_finished(instance, frames):
    registry = instance.registry
    with pytest.raises(sqlite3.ProgrammingError):
        registry.database.connection.execute("SELECT 1")
    assert (await lease_process(instance.path)).stdout.strip() == "acquired"
    with open_existing_track_database(instance.path) as observer:
        stored = read_events(observer.connection, "game")
    assert stored[-1]["type"] == "TurnSuspended"
    assert len(stored) == 4
    assert frames.messages == [
        {"type": "event", "game_id": "game", "event": stored[-1]}
    ]
    assert_admission_closed(instance)


async def queue_notification(instance, frames):
    game = instance.registry.game("game")
    await game.engine.suspend(1, "manual", "close boundary")
    await frames.entered.wait()
    assert len(read_events(instance.registry.database.connection, "game")) == 4
    assert not frames.messages
    return game


async def test_close_refuses_first_other_game_and_delivers_pending_real_frame(pending):
    instance, frames = pending
    await queue_notification(instance, frames)
    closing = await start_close(instance.registry)
    assert_admission_closed(instance)
    assert not closing.done()
    frames.release.set()
    assert await closing is None
    await assert_finished(instance, frames)


async def test_concurrent_and_repeated_close_share_safe_completion(pending):
    instance, frames = pending
    await queue_notification(instance, frames)
    first = await start_close(instance.registry)
    second = await start_close(instance.registry)
    assert not first.done() and not second.done()
    assert_admission_closed(instance)
    frames.release.set()
    assert await asyncio.gather(first, second) == [None, None]
    assert await instance.registry.close() is None
    await assert_finished(instance, frames)


async def test_cancelled_close_retains_admission_gate_and_lease_until_retry(pending):
    instance, frames = pending
    await queue_notification(instance, frames)
    closing = await start_close(instance.registry)
    closing.cancel()
    with pytest.raises(asyncio.CancelledError):
        await closing
    assert_admission_closed(instance)
    assert (await lease_process(instance.path)).stdout.strip() == "blocked"
    assert instance.registry.database.connection.execute("SELECT 1").fetchone()[0] == 1
    retry = await start_close(instance.registry)
    assert not retry.done()
    frames.release.set()
    assert await retry is None
    await assert_finished(instance, frames)


async def test_cancelled_concurrent_waiter_does_not_cancel_active_close(pending):
    instance, frames = pending
    await queue_notification(instance, frames)
    active = await start_close(instance.registry)
    waiter = await start_close(instance.registry)
    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter
    assert not active.done()
    assert_admission_closed(instance)
    assert (await lease_process(instance.path)).stdout.strip() == "blocked"
    frames.release.set()
    await active
    await instance.registry.close()
    await assert_finished(instance, frames)


async def test_cancelling_all_close_waiters_keeps_shutdown_retryable(pending):
    instance, frames = pending
    await queue_notification(instance, frames)
    first = await start_close(instance.registry)
    second = await start_close(instance.registry)
    first.cancel()
    second.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    with pytest.raises(asyncio.CancelledError):
        await second
    assert_admission_closed(instance)
    assert (await lease_process(instance.path)).stdout.strip() == "blocked"
    frames.release.set()
    await instance.registry.close()
    await assert_finished(instance, frames)


async def test_previously_admitted_tool_call_is_drained_before_trusted_close(pending):
    instance, frames = pending
    game = instance.registry.game("game")
    session = game.sessions[Seat.LANDLORD]
    entered = asyncio.Event()

    async def admitted():
        entered.set()
        return await session.dispatch("get_rules", {})

    async with game.tools.acquire_lock():
        active = asyncio.create_task(admitted())
        await entered.wait()
        assert not active.done()
    # 可信关闭前提：停止产生新调用，先 await 已开始入口，再关闭 registry。
    assert (await active)["rules_version"] == "r1"
    await frames.entered.wait()
    closing = await start_close(instance.registry)
    assert_admission_closed(instance)
    frames.release.set()
    await closing
    with pytest.raises(GameBoundaryError):
        await session.dispatch("get_rules", {})
    with pytest.raises(sqlite3.ProgrammingError):
        await game.engine.suspend(1, "manual", "closed")
    assert (await lease_process(instance.path)).stdout.strip() == "acquired"
    with open_existing_track_database(instance.path) as observer:
        stored = read_events(observer.connection, "game")
    assert frames.messages[0]["event"] == stored[-1]
    assert stored[-1]["type"] == "ToolCalled" and len(stored) == 4


async def test_close_without_pending_notifications_is_idempotent(tmp_path):
    instance = RuntimeHarness(tmp_path)
    # Harness 的凭证发行已暴露 game；这里仍验证无待通知的快速关闭分支。
    await asyncio.gather(instance.registry.close(), instance.registry.close())
    await instance.registry.close()
    assert_admission_closed(instance)
    assert (await lease_process(instance.path)).stdout.strip() == "acquired"
