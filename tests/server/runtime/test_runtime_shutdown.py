"""B2 有界隔离、Task 强引用、控制拒绝和可取消/可重试的 controller.close。"""

import asyncio

import pytest
from tests.server.director.referee_fault_support import asgi_socket
from tests.server.runtime.control_evidence import write_facts
from tests.server.runtime.control_stop_support import (
    StopBarrier,
    assert_closed_and_released,
    assert_open_and_leased,
    attempted,
)
from tests.server.runtime.control_support import (
    ControlHarness,
    ProviderGate,
    ScriptProvider,
    cancelled,
    response,
    started,
    submit,
)
from tests.server.runtime.test_runtime_close import PendingFrame

from pkddz.engine import GameBoundaryError, GameStatus, Seat
from pkddz.server import RefereeError
from pkddz.server.http.ws import Role, SyncIdentity


@pytest.mark.parametrize("result", [True, False])
async def test_noncooperative_timeout_isolates_until_actual_natural_done(
    tmp_path, result
):
    gate = ProviderGate(swallow=True, result=response(submit()))

    async def timed_out(task):
        assert not task.done()
        await gate.cancelled.wait()
        return result

    instance = ControlHarness(tmp_path, stop=timed_out)
    provider = instance.provider(script=[gate])
    try:
        task = instance.controller.launch("game")
        await gate.entered.wait()
        await assert_unavailable(instance.controller.suspend("game"))
        driver = instance.gates[("game", Seat.LANDLORD)].driver
        assert driver.task is task and not task.done()
        assert driver.isolated and driver.manual_hold
        assert len(provider.requests) == 1
        await assert_open_and_leased(instance)
        await assert_isolated_admissions(instance)
        write_facts(instance, "live-isolation-facts", tasks=(task,))
        gate.release.set()
        state = await task
        assert state.status == GameStatus.PLAYING and state.next_seat is Seat.FARMER_ONE
        assert driver.task is task and driver.manual_hold
        await instance.controller.suspend("game")
        assert driver.runtime.engine.state.status == GameStatus.SUSPENDED
    finally:
        gate.release.set()
        await instance.close()
    await assert_closed_and_released(instance)
    assert not provider.closed


async def assert_isolated_admissions(instance):
    with pytest.raises(RefereeError) as error:
        instance.controller.launch("game")
    assert error.value.status == 503
    await assert_unavailable(instance.controller.resume("game"))
    await assert_unavailable(instance.controller.suspend("game"))


async def assert_unavailable(operation):
    with pytest.raises(RefereeError) as error:
        await operation
    assert error.value.status == 503
    assert str(error.value) == "Game control unavailable"


async def test_isolated_live_task_prevents_close_and_keeps_lease_until_retry(tmp_path):
    gate = ProviderGate(swallow=True)

    async def timeout(task):
        await gate.cancelled.wait()
        return task.done()

    instance = ControlHarness(tmp_path, stop=timeout)
    provider = instance.provider(script=[gate])
    task = instance.controller.launch("game")
    try:
        await gate.entered.wait()
        await assert_unavailable(instance.controller.suspend("game"))
        await assert_unavailable(instance.controller.close())
        await assert_open_and_leased(instance)
        assert not task.done() and len(provider.requests) == 1
        with pytest.raises(GameBoundaryError):
            instance.controller.launch("other")
        with pytest.raises(GameBoundaryError):
            await instance.controller.resume("game")
        gate.release.set()
        await task
        await instance.controller.close()
        await instance.controller.close()
        await assert_closed_and_released(instance)
    finally:
        gate.release.set()
        await instance.controller.close()
    assert not provider.closed


async def test_false_wait_result_with_done_task_is_success_not_fake_timeout(tmp_path):
    barrier = StopBarrier()
    barrier.release.set()
    instance = ControlHarness(tmp_path, stop=barrier.wait)
    provider = instance.provider()
    try:
        task = await started(instance, provider)
        state = await instance.controller.suspend("game")
        assert state.status == GameStatus.SUSPENDED and task.cancelled()
        assert barrier.tasks == [task]
        assert not instance.gates[("game", Seat.LANDLORD)].driver.isolated
    finally:
        await instance.close()


@pytest.mark.parametrize("cancel_first", [False, True])
async def test_concurrent_close_waiter_cancel_and_retry_preserve_real_lease(
    tmp_path, cancel_first
):
    barrier = StopBarrier()
    instance = ControlHarness(tmp_path, stop=barrier.wait)
    provider = instance.provider()
    driver_task = await started(instance, provider)
    first = asyncio.create_task(instance.controller.close())
    await barrier.entered.wait()
    second = await attempted(instance.controller.close)
    second.cancel()
    await cancelled(second)
    try:
        assert driver_task.cancelled() and not first.done()
        assert_admission_closed(instance)
        await assert_open_and_leased(instance)
        if cancel_first:
            first.cancel()
            await cancelled(first)
            await assert_open_and_leased(instance)
        barrier.release.set()
        if not cancel_first:
            await first
        await instance.controller.close()
        await assert_closed_and_released(instance)
        assert barrier.tasks == [driver_task]
        assert not provider.closed
    finally:
        barrier.release.set()
        await instance.controller.close()


def assert_admission_closed(instance):
    with pytest.raises(GameBoundaryError, match="关闭"):
        instance.controller.launch("game")
    with pytest.raises(GameBoundaryError, match="关闭"):
        instance.controller.launch("other")


async def test_close_drains_actual_hub_after_drivers_and_cancelled_drain_retries(
    tmp_path,
):
    instance = ControlHarness(tmp_path)
    provider = instance.provider()
    frames = PendingFrame()
    socket = asgi_socket(frames.send)
    await instance.app.state.sync_hub.join(socket, SyncIdentity(Role.DIRECTOR))
    task = await started(instance, provider)
    closing = asyncio.create_task(instance.controller.close())
    try:
        await frames.entered.wait()
        assert task.cancelled()
        closing.cancel()
        await cancelled(closing)
        await assert_open_and_leased(instance)
        assert frames.messages == []
        frames.release.set()
        await instance.controller.close()
        await assert_closed_and_released(instance)
        assert [message["event"]["type"] for message in frames.messages] == [
            "TurnSuspended"
        ]
    finally:
        frames.release.set()
        await instance.controller.close()
        await instance.app.state.sync_hub.leave(socket)


async def test_close_stops_all_games_and_never_closes_injected_provider(tmp_path):
    instance = ControlHarness(tmp_path)
    first = instance.provider()
    second = instance.provider(game_id="other")
    tasks = [await started(instance, first), await started(instance, second, "other")]
    await asyncio.gather(instance.controller.close(), instance.controller.close())
    assert all(task.cancelled() for task in tasks)
    assert not first.closed and not second.closed
    await assert_closed_and_released(instance)
    assert all(isinstance(provider, ScriptProvider) for provider in (first, second))
