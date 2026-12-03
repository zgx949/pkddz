"""普通Arena与showmatch唯一活体准入，包括未确认取消和错误。"""

import asyncio
import sqlite3

import pytest
from tests.server.arena_support import client
from tests.server.showmatch.showmatch_sdk_support import HTTPGate, ScriptedSDK
from tests.server.showmatch.showmatch_support import (
    BOTS,
    bundle_at,
    fail_opening_at,
    start,
)
from tests.show.showmatch_fixtures import STAMP, header

from pkddz.engine.bidding import bid_game
from pkddz.server.director.referee_models import RefereeError
from pkddz.server.runtime.runtime_registry import GameRuntime
from pkddz.server.showmatch.live import showmatch_session
from pkddz.server.showmatch.showmatch_models import ShowmatchCreate
from pkddz.store import showmatch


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


@pytest.mark.parametrize(
    "stage",
    [
        "ledger",
        "seed",
        "header",
        "journal",
        "journal_io",
        "game",
        "register",
        "start_io",
        "launch",
        "launch_after",
    ],
)
async def test_initialization_failure_is_visible_controlled_and_owned(
    tmp_path, monkeypatch, stage
):
    bundle, model = await bundle_at(tmp_path, monkeypatch)
    session = bundle.showmatch.session
    try:
        async with client(bundle) as http:
            with monkeypatch.context() as fault:
                fail_opening_at(session, fault, stage)
                response = await http.post("/api/showmatch/games", json={})
            assert response.status_code == 503
            game_id = session.admission.owner_id
            opening = session.openings[game_id]
            assert session.current == game_id and opening.failure is not None
            assert model.requests == [] and model.providers == []
            active = (await http.get("/api/showmatch/status")).json()["active"]
            assert active["game_id"] == game_id and active["status"] == "error"
            assert (active["cursor"] is None) == (opening.owner is None)
            assert (await http.post("/api/arena/games", json={})).status_code == 409
            assert (await http.post("/api/showmatch/games", json={})).status_code == 409
            stopped = await http.post(f"/api/showmatch/games/{game_id}/stop", json={})
            check_opening_stop(opening, stopped, stage)
            assert model.requests == []
        assert session.ledger.game_ids() == (game_id,)
        assert session.ledger.game(game_id)[0] == 0
        assert session.ledger.game(game_id)[2] == 0
    finally:
        await bundle.close()


def check_opening_stop(opening, response, stage):
    if stage in ("journal_io", "start_io"):
        assert response.status_code == 503 and not opening.stopped
        assert opening.metadata()[0] == "error"
        return
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "stopped" and opening.stopped
    if opening.owner is None:
        assert response.json()["cursor"] is None and opening.game is None
        assert not opening.path.exists()
    if opening.game is not None and opening.game.task is not None:
        assert opening.game.task.done()


@pytest.mark.parametrize("residue", ["bad", "lock", "valid"])
async def test_unconfirmed_journal_residue_is_never_empty_initialization(
    tmp_path, monkeypatch, residue
):
    bundle, model = await bundle_at(tmp_path, monkeypatch)
    session = bundle.showmatch.session
    try:
        with monkeypatch.context() as fault:
            fail_opening_at(session, fault, "journal")
            with pytest.raises(OSError):
                await start(bundle)
        opening = session.openings[session.current]
        put_opening_residue(opening, residue)
        before = {p.name: p.read_bytes() for p in opening.path.parent.iterdir()}
        active = session.service_status()["active"]
        assert active["status"] == "error"
        assert (active["cursor"] is None) == (residue != "valid")
        with pytest.raises(RefereeError):
            await session.control(opening.game_id, "stop")
        assert not opening.stopped and session.admission.owner_id == opening.game_id
        assert {p.name: p.read_bytes() for p in opening.path.parent.iterdir()} == before
        assert session.ledger.spent is None and model.requests == []
    finally:
        await bundle.close()


def put_opening_residue(opening, kind):
    if kind == "bad":
        opening.path.write_text("{unconfirmed")
    elif kind == "lock":
        opening.path.with_name(opening.path.name + ".lock").touch()
    else:
        header = header_for_opening(opening)
        owner = showmatch.create_showmatch_journal(
            opening.path, bid_game.create_bid_record(header, STAMP)
        )
        owner.close()


def header_for_opening(opening):
    return header(game_id=opening.game_id)


async def test_unknown_reservation_cannot_retire_failed_initialization(
    tmp_path, monkeypatch
):
    model, gate = ScriptedSDK(), HTTPGate(swallow=True)
    model.before = gate
    bundle, _ = await bundle_at(tmp_path, monkeypatch, model=model)
    session = bundle.showmatch.session
    original = session._open

    async def fail_after_ready(opening):
        await original(opening)
        await gate.entered.wait()
        raise OSError("initialization reply interrupted with real HTTP in flight")

    monkeypatch.setattr(session, "_open", fail_after_ready)
    try:
        with pytest.raises(OSError):
            await start(bundle)
        await gate.entered.wait()
        opening = session.openings[session.current]
        session.controls.timeout = 0.01
        with pytest.raises(RefereeError):
            await session.control(opening.game_id, "stop")
        assert not opening.stopped and not opening.game.task.done()
        assert session.ledger.game(opening.game_id)[2] > 0
        assert session.metadata(opening.game_id)[0] == "error"
        gate.release.set()
        await asyncio.wait({opening.game.task}, timeout=5)
        with pytest.raises(RefereeError):
            await session.control(opening.game_id, "stop")
        assert session.ledger.spent is None and len(model.requests) == 1
    finally:
        gate.release.set()
        await bundle.close()


async def test_confirmed_journal_cursor_cannot_be_replaced_by_null_on_sql_failure(
    tmp_path, monkeypatch
):
    bundle, _ = await bundle_at(tmp_path, monkeypatch)
    session = bundle.showmatch.session
    try:
        with monkeypatch.context() as fault:
            fail_opening_at(session, fault, "register")
            with pytest.raises(OSError):
                await start(bundle)
        opening = session.openings[session.current]
        assert session.status(opening.game_id).cursor.journal_seq == 0

        def fail_read(*_args, **_kwargs):
            raise sqlite3.DatabaseError("offline snapshot unavailable")

        with monkeypatch.context() as fault:
            fault.setattr(showmatch_session, "read_facts", fail_read)
            with pytest.raises(sqlite3.DatabaseError):
                session.status(opening.game_id)
        assert session.status(opening.game_id).cursor.journal_seq == 0
    finally:
        await bundle.close()
