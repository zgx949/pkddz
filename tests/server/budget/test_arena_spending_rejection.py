import asyncio

import pytest
from tests.server.arena_support import (
    BOT_PLAYERS,
    FakeDeepSeek,
    arena_bundle,
    client,
)

from pkddz.engine import GameStatus
from pkddz.server.budget.arena_cost import ArenaBudgetError
from pkddz.server.director.referee_models import RefereeError
from pkddz.store import read_events


async def test_blocked_admission_has_explicit_json_without_new_game_or_cost(
    tmp_path, monkeypatch
):
    entered = asyncio.Event()

    async def pending(_request):
        entered.set()
        await asyncio.Event().wait()

    fake = FakeDeepSeek(gate=pending)
    bundle, _ = await arena_bundle(tmp_path, monkeypatch, fake=fake)
    try:
        async with client(bundle) as http:
            created = await http.post("/api/arena/games", json={"seed": 60})
            assert created.status_code == 201
            game_id = created.json()["active_game_id"]
            await asyncio.wait_for(entered.wait(), 2)
            stopped = await http.post(f"/api/arena/games/{game_id}/stop", json={})
            assert stopped.status_code == 200 and stopped.json()["status"] == "stopped"
            assert bundle.arena.ledger.data.blocked and bundle.arena.ledger.reserved > 0
            before = _admission_facts(bundle, fake)
            rejected = await http.post("/api/arena/games", json={"seed": 61})
            assert rejected.status_code == 503
            assert rejected.headers["content-type"] == "application/json"
            assert rejected.json() == {"detail": "Arena spending unavailable"}
            assert _admission_facts(bundle, fake) == before
            await _finish_local_game(bundle, http, fake, game_id)
    finally:
        await bundle.close()


def _admission_facts(bundle, fake):
    connection = bundle.database.connection
    return (
        bundle.arena.config.ledger_path.read_bytes(),
        tuple(bundle.arena.games),
        tuple(bundle.controller._drivers),
        tuple(connection.execute("SELECT id FROM games ORDER BY id").fetchall()),
        tuple(
            connection.execute(
                "SELECT game_id, seq FROM events ORDER BY game_id, seq"
            ).fetchall()
        ),
        len(fake.requests),
    )


async def _finish_local_game(bundle, http, fake, previous):
    facts = read_events(bundle.database.connection, previous)
    created = await http.post(
        "/api/arena/games", json={"players": BOT_PLAYERS, "seed": 61}
    )
    assert created.status_code == 201
    game_id = created.json()["active_game_id"]
    assert game_id != previous
    await asyncio.wait_for(asyncio.shield(bundle.arena.games[game_id].task), 5)
    state = bundle.registry.game(game_id).engine.state
    assert state.status == GameStatus.FINISHED and state.result is not None
    assert len(fake.requests) == 1 and bundle.arena.ledger.data.blocked
    assert read_events(bundle.database.connection, previous) == facts


@pytest.mark.parametrize("kind", ["budget", "generic"])
async def test_other_503_even_same_detail_keeps_original_generic_mask(
    tmp_path, monkeypatch, kind
):
    fake = FakeDeepSeek()
    bundle, _ = await arena_bundle(tmp_path, monkeypatch, fake=fake)
    failures = {"budget": _budget_failure, "generic": _generic_failure}
    monkeypatch.setattr(bundle.arena.ledger, "create", failures[kind])
    before = _admission_facts(bundle, fake)
    try:
        async with client(bundle) as http:
            response = await http.post("/api/arena/games", json={})
        assert response.status_code == 503
        assert response.headers["content-type"] == "application/json"
        assert response.json() == {"detail": "Resource unavailable"}
        assert not bundle.arena.games and not bundle.arena.ledger.data.games
        assert not fake.requests
        assert _admission_facts(bundle, fake) == before
    finally:
        await bundle.close()


def _budget_failure(_game_id, _cap):
    raise ArenaBudgetError("Arena spending unavailable")


def _generic_failure(_game_id, _cap):
    raise RefereeError(503, "Arena spending unavailable")
