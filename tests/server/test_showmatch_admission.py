"""普通Arena与showmatch唯一活体准入，包括未确认取消和错误。"""

import asyncio

import pytest
from tests.server.showmatch_sdk_support import HTTPGate, ScriptedSDK
from tests.server.showmatch_support import BOTS, bundle_at, start

from pkddz.server.referee_models import RefereeError
from pkddz.server.runtime_registry import GameRuntime
from pkddz.server.showmatch_models import ShowmatchCreate


async def test_two_creates_and_ordinary_arena_share_one_admission(
    tmp_path, monkeypatch
):
    model = ScriptedSDK()
    gate = HTTPGate()
    model.before = gate
    bundle, _ = await bundle_at(tmp_path, monkeypatch, model=model)
    try:
        session = bundle.showmatch.session
        first = await start(bundle)
        await gate.entered.wait()
        second, ordinary = await asyncio.gather(
            session.create(ShowmatchCreate()),
            bundle.arena.create(BOTS, 1, bundle.arena.config.game_cap_usd),
            return_exceptions=True,
        )
        assert isinstance(second, RefereeError) and second.status == 409
        assert isinstance(ordinary, RefereeError) and ordinary.status == 409
        assert bundle.arena.admission is session.admission
        assert session.admission.owner_id == first.game_id
    finally:
        gate.release.set()
        await bundle.close()


async def test_ordinary_running_blocks_showmatch_without_a_second_lock(
    tmp_path, monkeypatch
):
    bundle, _ = await bundle_at(tmp_path, monkeypatch)
    admission = bundle.arena.admission
    try:
        async with admission.lock:
            admission.claim("ordinary-active", lambda: "running")
        with pytest.raises(RefereeError, match="Arena game active"):
            await start(bundle)
        assert admission.owner_id == "ordinary-active"
        admission.release("ordinary-active")
    finally:
        await bundle.close()


async def test_unjoined_cancel_keeps_task_owner_and_explicit_retry(
    tmp_path, monkeypatch
):
    model = ScriptedSDK()
    gate = HTTPGate(swallow=True)
    model.before = gate
    bundle, _ = await bundle_at(tmp_path, monkeypatch, model=model)
    try:
        session = bundle.showmatch.session
        session.controls.timeout = 0.01
        result = await start(bundle)
        await gate.entered.wait()
        game = session.games[result.game_id]
        task = game.task
        with pytest.raises(RefereeError):
            await session.control(result.game_id, "stop")
        assert game.task is task and not task.done()
        assert session.admission.owner_id == game.game_id
        assert session.metadata(game.game_id)[0] == "error"
        with pytest.raises(RefereeError):
            await start(bundle, players=BOTS)
        gate.release.set()
        await asyncio.wait({task}, timeout=5)
        assert not any(
            r.type == "BidActionAccepted" for r in game.owner.journal.records
        )
        await session.control(result.game_id, "stop")
        assert task.done() and game.bid.state.status == "STOPPED"
        assert bundle.arena.ledger.spent is None
    finally:
        gate.release.set()
        await bundle.close()


async def test_strict_ordinary_start_error_retains_admission_until_explicit_stop(
    tmp_path, monkeypatch
):
    async def fail_start(_runtime):
        raise OSError("synthetic rejected start")

    bundle, _ = await bundle_at(tmp_path, monkeypatch)
    monkeypatch.setattr(GameRuntime, "start", fail_start)
    try:
        with pytest.raises(RefereeError):
            await bundle.arena.create(BOTS, 20, bundle.arena.config.game_cap_usd)
        game_id = bundle.arena.admission.owner_id
        assert game_id.startswith("arena-")
        assert bundle.arena.status(game_id)["status"] == "error"
        with pytest.raises(RefereeError):
            await start(bundle, players=BOTS)
        await bundle.arena.control(game_id, "stop")
        assert bundle.arena.status(game_id)["status"] == "stopped"
    finally:
        await bundle.close()
