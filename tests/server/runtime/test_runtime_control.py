"""B2 手动控制、精确 ACCEPTED 竞态、同局串行及停止者取消。"""

import asyncio

import pytest
from tests.agents.tooling.tool_support import initial_events
from tests.server.director.referee_fault_support import asgi_socket
from tests.server.runtime.control_support import (
    ControlHarness,
    response,
    started,
    submit,
)
from tests.server.runtime.test_runtime_close import PendingFrame

from pkddz.engine import GameBoundaryError, GameStatus, Seat
from pkddz.server import RuntimeController
from pkddz.server.http.ws import Role, SyncIdentity


async def test_cancel_before_agent_activation_uses_b1_manual_path(tmp_path):
    instance = ControlHarness(tmp_path)
    instance.external.add(("game", Seat.LANDLORD))
    try:
        game = instance.registry.game("game")
        turn = game.turn_runtime()
        task = instance.controller.launch("game")
        state = await instance.controller.suspend("game")
        assert task.cancelled() and state.status == GameStatus.SUSPENDED
        assert instance.factory_calls == []
        assert game.manual_suspension_seq == state.events[-1].seq
        instance.clock.advance(10000)
        assert turn.budget.snapshot().time_left_ms == 120000
        await instance.controller.resume("game")
        assert instance.registry.game("game").turn_runtime() is turn
        assert game.engine.state.status == GameStatus.PLAYING
    finally:
        await instance.close()


@pytest.mark.parametrize("state", ["dealt", "forfeited"])
async def test_suspend_resume_reject_nonplaying_without_false_events(tmp_path, state):
    facts = initial_events()
    if state == "dealt":
        facts = facts[:2]
    instance = ControlHarness(tmp_path, events=facts)
    try:
        game = instance.registry.game("game")
        if state == "forfeited":
            await game.engine.fault(1, Seat.LANDLORD, "timeout")
        before = instance.events()
        with pytest.raises(GameBoundaryError):
            await instance.controller.suspend("game")
        with pytest.raises(GameBoundaryError):
            await instance.controller.resume("game")
        assert instance.events() == before
    finally:
        await instance.close()


@pytest.mark.parametrize("next_action", ["suspend", "resume"])
async def test_accepted_turn_race_returns_conflict_holds_and_spares_new_account(
    tmp_path, next_action
):
    instance = ControlHarness(tmp_path)
    frames = PendingFrame()
    socket = asgi_socket(frames.send)
    await instance.app.state.sync_hub.join(socket, SyncIdentity(Role.DIRECTOR))
    stopped = asyncio.Event()
    controller = race_controller(instance, stopped)
    instance.provider(script=[response(submit())])
    instance.external.add(("game", Seat.FARMER_ONE))
    try:
        task = controller.launch("game")
        await frames.entered.wait()
        game = instance.registry.game("game")
        turn = game.turn_runtime()
        assert turn.turn_id == 2
        stopping = asyncio.create_task(controller.suspend("game"))
        await stopped.wait()
        assert task.cancelled()
        assert controller._drivers["game"].manual_hold
        frames.release.set()
        with pytest.raises(GameBoundaryError, match="已推进"):
            await stopping
        assert_new_account_untouched(instance, turn)
        await verify_next_explicit_action(controller, game, turn, next_action)
    finally:
        frames.release.set()
        await controller.close()
        await instance.app.state.sync_hub.leave(socket)


def assert_new_account_untouched(instance, turn):
    instance.clock.advance(19)
    assert turn.budget.snapshot().time_left_ms == 119981
    assert turn.budget.snapshot().queries_left == 16
    assert "TurnSuspended" not in [e["type"] for e in instance.events()]


def race_controller(instance, stopped):
    async def wait(task):
        await asyncio.wait({task})
        stopped.set()
        return False

    return RuntimeController(
        instance.registry, instance.factory, instance.controller._policy, wait_stop=wait
    )


async def verify_next_explicit_action(controller, game, turn, next_action):
    with pytest.raises(GameBoundaryError):
        controller.launch("game")
    await controller.control("game", next_action)
    if next_action == "suspend":
        assert game.engine.state.status == GameStatus.SUSPENDED
        assert game.manual_suspension_seq == game.engine.state.events[-1].seq
        await controller.resume("game")
    assert game.engine.state.status == GameStatus.PLAYING
    assert game.turn_runtime() is turn
    assert not controller._drivers["game"].manual_hold


async def test_concurrent_controls_share_b1_lock_and_emit_single_suspend(tmp_path):
    instance = ControlHarness(tmp_path)
    provider = instance.provider()
    try:
        task = await started(instance, provider)
        with pytest.raises(GameBoundaryError, match="活跃"):
            await instance.controller.resume("game")
        first, second = await asyncio.gather(
            instance.controller.suspend("game"),
            instance.registry.suspend_manual("other"),
        )
        assert task.cancelled()
        assert first.status == second.status == GameStatus.SUSPENDED
        await asyncio.gather(
            instance.controller.suspend("game"), instance.controller.suspend("game")
        )
        assert [e["type"] for e in instance.events()].count("TurnSuspended") == 1
        assert instance.registry.game("game").control_lock is provider_lock(instance)
        await instance.controller.resume("other")
        assert instance.registry.game("other").engine.state.status == GameStatus.PLAYING
    finally:
        await instance.close()


def provider_lock(instance):
    return instance.gates[("game", Seat.LANDLORD)].driver.runtime.control_lock


async def test_stopping_caller_cancel_keeps_hold_and_can_retry(tmp_path):
    entered, release = asyncio.Event(), asyncio.Event()

    async def wait(task):
        await asyncio.wait({task})
        entered.set()
        await release.wait()
        return True

    instance = ControlHarness(tmp_path, stop=wait)
    provider = instance.provider()
    try:
        task = await started(instance, provider)
        stopping = asyncio.create_task(instance.controller.suspend("game"))
        await entered.wait()
        stopping.cancel()
        with pytest.raises(asyncio.CancelledError):
            await stopping
        assert task.cancelled()
        assert instance.gates[("game", Seat.LANDLORD)].driver.manual_hold
        assert (
            instance.registry.database.connection.execute("SELECT 1").fetchone()[0] == 1
        )
        state = await instance.controller.suspend("game")
        assert state.status == GameStatus.SUSPENDED
    finally:
        release.set()
        await instance.close()


async def test_unowned_pause_cannot_be_adopted_or_recovered(tmp_path):
    instance = ControlHarness(tmp_path)
    provider = instance.provider()
    try:
        await started(instance, provider)
        await instance.controller.suspend("game")
        game = instance.registry.game("game")
        await game.engine.resume(1)
        await game.engine.suspend(1, "manual", "another controller")
        before = instance.events()
        with pytest.raises(GameBoundaryError):
            await instance.controller.suspend("game")
        with pytest.raises(GameBoundaryError):
            await instance.controller.resume("game")
        assert instance.events() == before
    finally:
        await instance.close()


@pytest.mark.parametrize("value", [True, None, "5", float("inf"), float("nan"), 0, -1])
async def test_invalid_timeout_and_dependency_types_fail_before_task(tmp_path, value):
    instance = ControlHarness(tmp_path)
    try:
        with pytest.raises((ValueError, TypeError)):
            RuntimeController(
                instance.registry,
                instance.factory,
                instance.controller._policy,
                stop_timeout_s=value,
            )
        assert instance.factory_calls == []
    finally:
        await instance.close()
