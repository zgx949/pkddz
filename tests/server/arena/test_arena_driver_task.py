import asyncio
from decimal import Decimal

import pytest
from tests.server.arena_support import BOT_PLAYERS, arena_bundle, client
from tests.server.runtime.control_support import ControlHarness, started

from pkddz.agents import BaseAgent
from pkddz.engine import GameBoundaryError, GameStatus
from pkddz.server.arena import arena_config
from pkddz.server.director.referee_models import RefereeError
from pkddz.server.runtime.runtime_driver import GameDriver


@pytest.mark.parametrize("game_id", ["", None, 0, True])
async def test_driver_task_invalid_identity_does_not_attach(tmp_path, game_id):
    instance = ControlHarness(tmp_path)
    try:
        before = tuple(instance.registry._games)
        with pytest.raises(GameBoundaryError, match="非空局标识"):
            instance.controller.driver_task(game_id)
        assert tuple(instance.registry._games) == before
        assert not instance.controller._drivers
    finally:
        await instance.close()


def _forbidden_attach(*_args):
    raise AssertionError("A read-only query must not attach or check admission")


async def test_driver_task_unknown_is_readonly_without_registry_access(
    tmp_path, monkeypatch
):
    instance = ControlHarness(tmp_path)
    try:
        before = tuple(instance.registry._games)
        with monkeypatch.context() as patch:
            patch.setattr(instance.registry, "game", _forbidden_attach)
            patch.setattr(instance.controller, "_driver", _forbidden_attach)
            patch.setattr(instance.controller, "_require_open", _forbidden_attach)
            assert instance.controller.driver_task("other") is None
            assert instance.controller.driver_task("missing") is None
        assert tuple(instance.registry._games) == before
        assert not instance.controller._drivers
    finally:
        await instance.close()


async def test_driver_task_initial_resume_and_closed_identity(tmp_path):
    instance = ControlHarness(tmp_path)
    provider = instance.provider()
    try:
        first = await started(instance, provider)
        _assert_readonly(instance, first)
        await instance.controller.suspend("game")
        _assert_readonly(instance, first)
        await instance.controller.resume("game")
        replacement = instance.controller.driver_task("game")
        assert replacement is not first and first.cancelled()
        _assert_readonly(instance, replacement)
        await instance.close()
        _assert_readonly(instance, replacement)
        assert instance.controller._closed and instance.controller._closing
        with pytest.raises(GameBoundaryError):
            instance.controller.launch("game")
    finally:
        await instance.close()


def _assert_readonly(instance, expected):
    controller = instance.controller
    driver = controller._drivers["game"]
    before = (dict(vars(controller)), dict(vars(driver)), dict(vars(instance.registry)))
    flags = (
        driver.manual_hold,
        driver.isolated,
        controller._closing,
        controller._closed,
    )
    assert controller.driver_task("game") is expected
    assert controller.driver_task("absent") is None
    assert (
        dict(vars(controller)),
        dict(vars(driver)),
        dict(vars(instance.registry)),
    ) == before
    assert (
        driver.manual_hold,
        driver.isolated,
        controller._closing,
        controller._closed,
    ) == flags


async def _not_joined(_task):
    return False


async def test_driver_task_isolation_and_closing_keep_exact_owner(tmp_path):
    instance = ControlHarness(tmp_path, stop=_not_joined)
    provider = instance.provider()
    provider.block.swallow = True
    try:
        owner = await started(instance, provider)
        with pytest.raises(RefereeError):
            await instance.controller.suspend("game")
        assert instance.controller._drivers["game"].isolated and not owner.done()
        _assert_readonly(instance, owner)
        with pytest.raises(RefereeError):
            await instance.controller.close()
        assert instance.controller._closing and not instance.controller._closed
        _assert_readonly(instance, owner)
    finally:
        provider.block.release.set()
        await asyncio.gather(owner, return_exceptions=True)
        await instance.close()


async def test_resume_before_restart_failure_does_not_observe_old_task(
    tmp_path, monkeypatch
):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch)
    try:
        result = await bundle.arena.create(tuple(BOT_PLAYERS), 60, Decimal("0.50"))
        game_id = result["active_game_id"]
        await bundle.arena.control(game_id, "pause")
        game = bundle.arena.games[game_id]
        previous = bundle.controller.driver_task(game_id)
        runtime = bundle.registry.game(game_id)
        with monkeypatch.context() as patch:
            patch.setattr(BaseAgent, "resume", _failed_resume)
            async with client(bundle) as http:
                response = await http.post(
                    f"/api/arena/games/{game_id}/resume", json={}
                )
        assert response.status_code == 409 and response.json() == {
            "detail": "Game state conflict"
        }
        assert bundle.controller.driver_task(game_id) is previous is game.task
        assert previous.cancelled() and not game.started.is_set()
        assert not bundle.arena.lock.locked() and game.error is None
        assert runtime.engine.state.status == GameStatus.SUSPENDED
        assert (await bundle.arena.control(game_id, "resume"))["status"] == "running"
        assert (await bundle.arena.control(game_id, "stop"))["status"] == "stopped"
    finally:
        await bundle.close()


async def _failed_resume(_agent):
    raise GameBoundaryError("synthetic-sensitive-before-restart-failure")


def _delayed_driver(original, entered, release, previous):
    async def run(driver):
        if asyncio.current_task() is not previous:
            entered.set()
            await release.wait()
        return await original(driver)

    return run


async def test_resume_readiness_timeout_preserves_live_driver_and_admission(
    tmp_path, monkeypatch
):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch)
    entered, release = asyncio.Event(), asyncio.Event()
    try:
        result = await bundle.arena.create(tuple(BOT_PLAYERS), 60, Decimal("0.50"))
        game_id = result["active_game_id"]
        await bundle.arena.control(game_id, "pause")
        previous = bundle.controller.driver_task(game_id)
        with monkeypatch.context() as patch:
            patch.setattr(arena_config, "_START_TIMEOUT_S", 0.05)
            patch.setattr(
                GameDriver,
                "_run",
                _delayed_driver(GameDriver._run, entered, release, previous),
            )
            async with client(bundle) as http:
                response = await http.post(
                    f"/api/arena/games/{game_id}/resume", json={}
                )
        assert entered.is_set() and response.status_code == 503
        assert response.json() == {"detail": "Resource unavailable"}
        owner = bundle.controller.driver_task(game_id)
        assert owner is not previous and owner is bundle.arena.games[game_id].task
        assert not owner.done() and not owner.cancelling()
        await _assert_timeout_retains_admission(bundle, game_id)
        release.set()
        await asyncio.wait_for(bundle.arena.games[game_id].started.wait(), 2)
        assert (await bundle.arena.control(game_id, "stop"))["status"] == "stopped"
        assert (await bundle.arena.create(tuple(BOT_PLAYERS), 61, Decimal("0.50")))[
            "active_game_id"
        ] != game_id
    finally:
        release.set()
        await bundle.close()


async def _assert_timeout_retains_admission(bundle, game_id):
    assert not bundle.arena.lock.locked() and bundle.arena.current == game_id
    status = bundle.arena.status(game_id)
    assert status["status"] == "error" and status["error"]
    assert not bundle.arena.ledger._closed and not bundle.arena.providers.closed
    with pytest.raises(RefereeError) as rejected:
        await bundle.arena.create(tuple(BOT_PLAYERS), 61, Decimal("0.50"))
    assert rejected.value.status == 409


async def test_resume_account_failure_has_exact_owner_and_can_stop(
    tmp_path, monkeypatch
):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch)
    try:
        created = await bundle.arena.create(tuple(BOT_PLAYERS), 60, Decimal("0.50"))
        game_id = created["active_game_id"]
        await bundle.arena.control(game_id, "pause")
        previous = bundle.controller.driver_task(game_id)
        runtime = bundle.registry.game(game_id)
        original = runtime.turn_runtime

        def account():
            owner = bundle.controller.driver_task(game_id)
            if owner is not previous and asyncio.current_task() is owner:
                raise OSError("synthetic-sensitive-account-failure")
            return original()

        monkeypatch.setattr(runtime, "turn_runtime", account)
        resumed = await asyncio.wait_for(bundle.arena.control(game_id, "resume"), 2)
        owner = bundle.controller.driver_task(game_id)
        assert owner is not previous and owner is bundle.arena.games[game_id].task
        assert owner.done() and isinstance(owner.exception(), OSError)
        assert (
            resumed["status"] == "error"
            and resumed["error"] == "Arena execution paused; explicit control required"
        )
        assert not bundle.arena.lock.locked() and bundle.arena.ledger.committed == 0
        assert (await bundle.arena.control(game_id, "stop"))["status"] == "stopped"
        assert (await bundle.arena.create(tuple(BOT_PLAYERS), 61, Decimal("0.50")))[
            "active_game_id"
        ] != game_id
    finally:
        await bundle.close()


async def test_initial_start_timeout_does_not_release_live_dealt_game(
    tmp_path, monkeypatch
):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch)
    entered, release = asyncio.Event(), asyncio.Event()
    try:
        with monkeypatch.context() as patch:
            patch.setattr(arena_config, "_START_TIMEOUT_S", 0.05)
            patch.setattr(
                GameDriver,
                "_run",
                _delayed_driver(GameDriver._run, entered, release, None),
            )
            async with client(bundle) as http:
                response = await http.post(
                    "/api/arena/games", json={"players": BOT_PLAYERS}
                )
        assert entered.is_set() and response.status_code == 503
        assert response.json() == {"detail": "Resource unavailable"}
        game_id = bundle.arena.current
        owner = bundle.controller.driver_task(game_id)
        assert not owner.done() and not owner.cancelling()
        assert bundle.registry.game(game_id).engine.state.status == GameStatus.DEALT
        await _assert_timeout_retains_admission(bundle, game_id)
        release.set()
        await asyncio.wait_for(bundle.arena.games[game_id].started.wait(), 2)
        assert (await bundle.arena.control(game_id, "stop"))["status"] == "stopped"
    finally:
        release.set()
        await bundle.close()


async def test_cancelled_resume_waiter_keeps_replacement_owned_and_controllable(
    tmp_path, monkeypatch
):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch)
    entered, release = asyncio.Event(), asyncio.Event()
    try:
        result = await bundle.arena.create(tuple(BOT_PLAYERS), 60, Decimal("0.50"))
        game_id = result["active_game_id"]
        await bundle.arena.control(game_id, "pause")
        previous = bundle.controller.driver_task(game_id)
        monkeypatch.setattr(
            GameDriver,
            "_run",
            _delayed_driver(GameDriver._run, entered, release, previous),
        )
        resumer = asyncio.create_task(bundle.arena.control(game_id, "resume"))
        await asyncio.wait_for(entered.wait(), 2)
        resumer.cancel()
        with pytest.raises(asyncio.CancelledError):
            await resumer
        owner = bundle.controller.driver_task(game_id)
        assert owner is not previous and owner is bundle.arena.games[game_id].task
        assert not owner.done() and not owner.cancelling()
        assert not bundle.arena.lock.locked() and bundle.arena.current == game_id
        assert not bundle.arena.ledger._closed and not bundle.arena.providers.closed
        assert (await bundle.arena.control(game_id, "stop"))["status"] == "stopped"
    finally:
        release.set()
        await bundle.close()
