import asyncio

import pytest
from tests.server.arena_support import (
    BOT_PLAYERS,
    HEADERS,
    KEY,
    FakeDeepSeek,
    arena_bundle,
    client,
)
from tests.server.bootstrap.serve_support import REFEREE, fixture_manifest

from pkddz.engine import GameStatus
from pkddz.server.bootstrap.serve_config import load_manifest
from pkddz.server.serve import create_serve_app
from pkddz.store import read_events, read_game, read_llm_calls


async def test_default_off_has_no_routes_ledger_or_model_client(tmp_path, monkeypatch):
    path, _ = fixture_manifest(tmp_path)
    monkeypatch.setattr(FakeDeepSeek, "handle", forbidden)
    bundle = create_serve_app(load_manifest(path), REFEREE)
    await bundle.start()
    try:
        async with client(bundle) as http:
            response = await http.get("/api/arena/status")
        assert response.status_code == 404
        assert bundle.arena is None
        assert not (tmp_path / "arena-ledger.json").exists()
    finally:
        await bundle.close()


async def forbidden(*_args):
    raise AssertionError("default-off must not create any model request")


@pytest.mark.parametrize("fake_model", [False, True])
async def test_complete_game_facts_audit_media_and_sequential_games(
    tmp_path, monkeypatch, *, fake_model
):
    fake = None
    players = BOT_PLAYERS
    if fake_model:
        fake = FakeDeepSeek()
        players = ["deepseek", "greedy_bot", "deepseek"]
    bundle, speech = await arena_bundle(tmp_path, monkeypatch, fake=fake)
    try:
        async with client(bundle) as http:
            initial = (await http.get("/api/arena/status")).json()
            assert initial["status"] == "idle" and initial["calls"] == 0
            assert initial["deepseek_configured"] is fake_model
            response = await http.post(
                "/api/arena/games", json={"players": players, "seed": 60}
            )
            assert response.status_code == 201, response.text
            game_id = response.json()["active_game_id"]
            await bundle.arena.games[game_id].task
            await _check_terminal(http, bundle, game_id, speech)
            calls = read_llm_calls(bundle.database.connection, game_id)
            assert calls and {call.seat for call in calls} == {0, 1, 2}
            assert all(call.error is None for call in calls)
            assert KEY not in repr(calls)
            if fake_model:
                assert len(fake.requests) > 3
                assert {call.agent_id for call in calls if call.input_tokens} == {
                    "arena-0-deepseek",
                    "arena-2-deepseek",
                }
            next_game = await http.post(
                "/api/arena/games", json={"players": BOT_PLAYERS}
            )
            assert next_game.status_code == 201
            assert next_game.json()["active_game_id"] != game_id
    finally:
        await bundle.close()


async def _check_terminal(http, bundle, game_id, speech):
    response = await http.get(f"/api/arena/games/{game_id}/live")
    assert response.status_code == 200, response.text
    live = response.json()
    assert live["status"] == "finished" and live["state"]["result"] is not None
    assert live["thinking_seat"] is None
    facts = read_events(bundle.database.connection, game_id)
    assert live["seq"] == facts[-1]["seq"]
    assert [event["type"] for event in facts[:2]] == ["GameCreated", "Dealt"]
    assert facts[-1]["type"] == "GameFinished"
    assert read_game(bundle.database.connection, game_id).status == "FINISHED"
    synthesized = len(speech.calls)
    same = (await http.get(f"/api/arena/games/{game_id}/live")).json()
    assert same["seq"] == live["seq"] and same["timeline"] == live["timeline"]
    assert len(speech.calls) == synthesized
    audio = next(
        clip["payload"]["src"]
        for clip in live["timeline"]["clips"]
        if clip["track"].startswith("audio:")
    )
    assert (await http.get(audio)).status_code == 200


async def test_concurrent_create_one_active_game(tmp_path, monkeypatch):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch)
    try:
        async with client(bundle) as http:
            responses = await asyncio.gather(
                http.post("/api/arena/games", json={"players": BOT_PLAYERS}),
                http.post("/api/arena/games", json={"players": BOT_PLAYERS}),
            )
        assert sorted(response.status_code for response in responses) == [201, 409]
        assert len(bundle.arena.games) == 1
    finally:
        await bundle.close()


async def test_manual_pause_resume_stop_preserves_real_prefix(tmp_path, monkeypatch):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch)
    try:
        async with client(bundle) as http:
            created = await http.post("/api/arena/games", json={"players": BOT_PLAYERS})
            game_id = created.json()["active_game_id"]
            await asyncio.sleep(0)
            paused = await http.post(f"/api/arena/games/{game_id}/pause", json={})
            assert paused.status_code == 200 and paused.json()["status"] == "paused"
            before = (await http.get(f"/api/arena/games/{game_id}/live")).json()
            assert before["thinking_seat"] is None
            resumed = await http.post(f"/api/arena/games/{game_id}/resume", json={})
            assert resumed.status_code == 200
            await asyncio.sleep(0)
            stopped = await http.post(f"/api/arena/games/{game_id}/stop", json={})
            assert stopped.status_code == 200 and stopped.json()["status"] == "stopped"
            facts = read_events(bundle.database.connection, game_id)
            assert facts[-1]["type"] == "TurnSuspended"
            assert not any(
                event["type"] in ("GameForfeited", "GameFinished") for event in facts
            )
            assert (
                bundle.registry.game(game_id).engine.state.status
                == GameStatus.SUSPENDED
            )
            assert (
                await http.post(f"/api/arena/games/{game_id}/resume", json={})
            ).status_code == 409
            next_game = await http.post(
                "/api/arena/games", json={"players": BOT_PLAYERS}
            )
            assert next_game.status_code == 201
            after = (await http.get(f"/api/arena/games/{game_id}/live")).json()
            assert after["status"] == "stopped" and after["seq"] > before["seq"]
    finally:
        await bundle.close()


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://outside.invalid"},
        {"Origin": "null"},
        {"Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "same-site"},
        {"X-Arena-Request": "0"},
        {"Content-Type": "text/plain"},
        {"Host": "outside.invalid:8100"},
        {"Host": "127.0.0.1:9999"},
    ],
)
async def test_csrf_rejected_before_creating_or_spending(
    tmp_path, monkeypatch, headers
):
    fake = FakeDeepSeek()
    bundle, _ = await arena_bundle(tmp_path, monkeypatch, fake=fake)
    try:
        async with client(bundle) as http:
            response = await http.post("/api/arena/games", json={}, headers=headers)
        assert response.status_code == 403 and not bundle.arena.games
        assert fake.requests == [] and bundle.arena.ledger.committed == 0
        assert KEY not in response.text
    finally:
        await bundle.close()


@pytest.mark.parametrize("peer", ["192.0.2.1", "outside.invalid"])
async def test_reads_and_writes_require_loopback_peer(tmp_path, monkeypatch, peer):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch)
    try:
        async with client(bundle, host=peer) as http:
            assert (await http.get("/api/arena/status")).status_code == 403
            assert (await http.post("/api/arena/games", json={})).status_code == 403
    finally:
        await bundle.close()


@pytest.mark.parametrize(
    "body",
    [
        {"players": ["deepseek"]},
        {"seed": True},
        {"api_key": KEY},
        {"cost_cap_usd": "NaN"},
        {"cost_cap_usd": "0.51"},
        {"cost_cap_usd": "-1"},
        {"players": ["fake", "greedy_bot", "random_bot"]},
    ],
)
async def test_bad_inputs_are_static_and_never_echo_secrets(
    tmp_path, monkeypatch, body
):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch)
    try:
        async with client(bundle) as http:
            response = await http.post("/api/arena/games", json=body)
            assert response.status_code == 422
            assert response.json() == {"detail": "Invalid request"}
            assert KEY not in response.text and bundle.arena.games == {}
    finally:
        await bundle.close()


async def test_missing_header_duplicate_json_and_missing_key(tmp_path, monkeypatch):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch)
    try:
        async with client(bundle) as http:
            http.headers.clear()
            assert (await http.post("/api/arena/games", json={})).status_code == 403
            response = await http.post(
                "/api/arena/games",
                content='{"seed":1,"seed":2}',
                headers={**HEADERS, "Content-Type": "application/json"},
            )
            assert response.status_code == 422
            response = await http.post("/api/arena/games", json={}, headers=HEADERS)
            assert response.status_code == 503
            assert not bundle.arena.games
    finally:
        await bundle.close()


async def test_shutdown_gate_rejects_arena_and_keeps_secrets_private(
    tmp_path, monkeypatch
):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch, fake=FakeDeepSeek())
    bundle.app.begin_shutdown()
    async with client(bundle) as http:
        response = await http.get("/api/arena/status")
        assert response.status_code == 503 and KEY not in response.text
    await bundle.close()
    assert bundle.arena.ledger._closed
