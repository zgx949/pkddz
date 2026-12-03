"""B2 终局精确取消、控制准入、活等待者取消及外部关闭前提。"""

import asyncio
import json

import pytest
from tests.server.director.referee_fault_support import Frames, asgi_socket
from tests.server.runtime.control_stop_support import (
    assert_closed_and_released,
    assert_open_and_leased,
    attempted,
)
from tests.server.runtime.control_support import (
    ControlHarness,
    MinimalProvider,
    ProviderGate,
    cancelled,
    started,
)
from tests.server.runtime.test_runtime_close import PendingFrame
from tests.server.runtime.test_runtime_control import race_controller

from pkddz.agents import DriverPolicy
from pkddz.engine import GameBoundaryError, GameStatus, Seat
from pkddz.server import RefereeError, RuntimeController
from pkddz.server.http.ws import Role, SyncIdentity


class TerminalFrame(Frames):
    """只在真实导演 GameFinished 数据帧处门控，前面完整对局照常发送。"""

    def __init__(self):
        """用事件精确定位终局提交后/驱动 drain 尚未返回的窗口。"""
        super().__init__()
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def send(self, frame):
        """仍经过真实 Starlette WebSocket 与原帧收集器。"""
        if frame["type"] == "websocket.send":
            event = json.loads(frame["text"])["event"]
            if event["type"] == "GameFinished":
                self.entered.set()
                await self.release.wait()
        await super().send(frame)


async def test_terminal_exact_race_rejects_suspend_without_false_pause_or_penalty(
    tmp_path,
):
    instance = ControlHarness(tmp_path)
    for seat in Seat:
        instance.providers[("game", seat)] = MinimalProvider()
    frames = TerminalFrame()
    socket = asgi_socket(frames.send)
    await instance.app.state.sync_hub.join(socket, SyncIdentity(Role.DIRECTOR))
    stopped = asyncio.Event()
    controller = race_controller(instance, stopped)
    try:
        task = controller.launch("game")
        await frames.entered.wait()
        game = instance.registry.game("game")
        assert game.engine.state.status == GameStatus.FINISHED
        before = instance.events()
        stopping = asyncio.create_task(controller.suspend("game"))
        await stopped.wait()
        frames.release.set()
        with pytest.raises(GameBoundaryError, match="不能暂停"):
            await stopping
        assert task.cancelled()
        assert instance.events() == before
        assert before[-1]["type"] == "GameFinished"
        assert not any(e["type"] in ("TurnSuspended", "GameForfeited") for e in before)
        with pytest.raises(GameBoundaryError):
            await controller.resume("game")
    finally:
        frames.release.set()
        await controller.close()
        await instance.app.state.sync_hub.leave(socket)


@pytest.mark.parametrize("operation", ["suspend", "close"])
async def test_cancel_waiter_with_live_driver_retains_isolation_until_natural_done(
    tmp_path, operation
):
    provider_gate = ProviderGate(swallow=True)
    entered, release = asyncio.Event(), asyncio.Event()

    async def wait(task):
        await provider_gate.cancelled.wait()
        entered.set()
        await release.wait()
        return task.done()

    instance = ControlHarness(tmp_path, stop=wait)
    instance.provider(script=[provider_gate])
    driver_task = instance.controller.launch("game")
    await provider_gate.entered.wait()
    try:
        waiter = asyncio.create_task(stop_operation(instance, operation))
        await entered.wait()
        waiter.cancel()
        await cancelled(waiter)
        assert not driver_task.done()
        await assert_open_and_leased(instance)
        with pytest.raises(RefereeError) as error:
            await instance.controller.close()
        assert error.value.status == 503
        provider_gate.release.set()
        await driver_task
        await instance.controller.close()
        await assert_closed_and_released(instance)
    finally:
        provider_gate.release.set()
        release.set()
        await instance.controller.close()


async def stop_operation(instance, operation):
    if operation == "close":
        await instance.controller.close()
        return
    await instance.controller.suspend("game")


@pytest.mark.parametrize(
    "field", ["registry", "factory", "policy", "policy_wait", "stop"]
)
async def test_explicit_dependency_guards_reject_bad_types(tmp_path, field):
    instance = ControlHarness(tmp_path)
    arguments = {
        "registry": instance.registry,
        "agent_factory": instance.factory,
        "policy": instance.controller._policy,
    }
    try:
        if field in ("registry", "policy"):
            arguments[field] = object()
        if field == "factory":
            arguments["agent_factory"] = None
        if field == "policy_wait":
            arguments["policy"] = DriverPolicy(arguments["policy"].retry, None)
        if field == "stop":
            arguments["wait_stop"] = object()
        with pytest.raises(TypeError):
            RuntimeController(**arguments)
        assert instance.factory_calls == []
    finally:
        await instance.close()


async def test_external_session_work_is_drained_by_assembly_before_close(tmp_path):
    instance = ControlHarness(tmp_path)
    game = instance.registry.game("game")
    session = instance.registry.session("game", Seat.LANDLORD)
    completed = await session.dispatch("get_rules", {})
    assert completed["rules_version"]
    await game.engine.drain_notifications()
    await instance.controller.close()
    await assert_closed_and_released(instance)


async def test_playing_resume_is_idle_idempotent_and_invalid_action_is_rejected(
    tmp_path,
):
    instance = ControlHarness(tmp_path)
    try:
        before = instance.registry.game("game").engine.state
        assert await instance.controller.resume("game") is before
        assert await instance.controller.resume("game") is before
        assert instance.factory_calls == []
        with pytest.raises(GameBoundaryError):
            await instance.controller.control("game", "wrong")
        with pytest.raises(GameBoundaryError):
            instance.controller.launch(None)
    finally:
        await instance.close()


async def test_suspend_cannot_return_success_after_concurrent_resume(tmp_path):
    instance = ControlHarness(tmp_path)
    instance.external.add(("game", Seat.LANDLORD))
    game = instance.registry.game("game")
    frames = PendingFrame()
    socket = asgi_socket(frames.send)
    await instance.app.state.sync_hub.join(socket, SyncIdentity(Role.DIRECTOR))
    try:
        pausing = asyncio.create_task(instance.controller.suspend("game"))
        await frames.entered.wait()
        resuming = await attempted(lambda: instance.controller.resume("game"))
        assert game.engine.state.status == GameStatus.PLAYING
        frames.release.set()
        with pytest.raises(GameBoundaryError):
            await pausing
        await resuming
    finally:
        frames.release.set()
        await instance.close()
        await instance.app.state.sync_hub.leave(socket)


async def test_old_gate_resume_noop_does_not_clear_unrestored_witness(tmp_path):
    instance = ControlHarness(tmp_path)
    provider = instance.provider()
    try:
        await started(instance, provider)
        await instance.controller.suspend("game")
        gate = instance.gates[("game", Seat.LANDLORD)]
        owned = gate.owned_runtime
        game = instance.registry.game("game")
        await game.engine.resume(1)
        await game.engine.submit(Seat.LANDLORD, 1, "external", "3")
        assert game.engine.state.turn.payload.turn_id == 2
        await gate.resume()
        assert gate.owned_runtime is owned
    finally:
        await instance.close()
