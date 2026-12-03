"""Role-specific replay identity and pending speech must not own game execution."""

import asyncio
import json

from tests.server.arena_support import FakeDeepSeek, arena_bundle, client
from tests.server.roles.seat_roles_support import chosen_roles

from pkddz.server.roles.seat_roles_store import DIRECTORY, read_snapshot


async def test_custom_roles_do_not_make_driver_wait_for_pending_tts(
    tmp_path, monkeypatch
):
    model_entered, model_release = asyncio.Event(), asyncio.Event()
    speech_entered, speech_release = asyncio.Event(), asyncio.Event()
    plain = FakeDeepSeek()
    counter = {"calls": 0}

    async def gate(request):
        # One explicit model gate creates an action prefix before the TTS read.
        counter["calls"] += 1
        if counter["calls"] == 2:
            model_entered.set()
            await model_release.wait()
        return await plain.handle(request)

    bundle, speech = await arena_bundle(
        tmp_path, monkeypatch, fake=FakeDeepSeek(gate=gate)
    )
    original_speech = speech.synthesize

    async def blocked_speech(text, voice):
        speech_entered.set()
        await speech_release.wait()
        return await original_speech(text, voice)

    monkeypatch.setattr(speech, "synthesize", blocked_speech)
    try:
        game_id = await create_role_game(bundle)
        saved = read_snapshot(bundle.database.path, game_id)
        await asyncio.wait_for(model_entered.wait(), 5)
        reader = asyncio.create_task(bundle.arena.live(game_id))
        await asyncio.wait_for(speech_entered.wait(), 5)
        model_release.set()
        await assert_driver_free(bundle, game_id, reader, saved)
        speech_release.set()
        assert (await reader)["timeline"]["seats"][0]["display_name"] == "掌柜甲"
    finally:
        model_release.set()
        speech_release.set()
        await bundle.close()


async def test_legacy_missing_snapshot_keeps_original_shape_and_does_not_backfill(
    tmp_path, monkeypatch
):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch)
    try:
        async with client(bundle) as http:
            response = await http.post(
                "/api/arena/games", json={"players": ["greedy_bot"] * 3, "seed": 60}
            )
            game_id = response.json()["active_game_id"]
            await bundle.arena.games[game_id].task
            path = tmp_path / DIRECTORY / (game_id + ".json")
            # Facts contain no new fields, exactly like a pre-feature game.
            path.unlink()
            live = (await http.get(f"/api/arena/games/{game_id}/live")).json()
        assert live["role_labels"] is None
        assert live["timeline"]["rev"] == 1
        assert [seat["display_name"] for seat in live["timeline"]["seats"]] == [
            "Greedy Bot"
        ] * 3
        assert not path.exists()
        assert "role" not in json.dumps(
            bundle.registry.game(game_id).engine.state.created.payload.model_dump()
        )
    finally:
        await bundle.close()


async def create_role_game(bundle):
    """Start via ordinary same-origin HTTP after full role input validation."""
    async with client(bundle) as http:
        response = await http.post(
            "/api/arena/games",
            json={
                "players": ["deepseek"] * 3,
                "roles": [role.model_dump(mode="json") for role in chosen_roles()],
                "seed": 60,
            },
        )
    return response.json()["active_game_id"]


async def assert_driver_free(bundle, game_id, reader, saved):
    """Driver completion must not require the read side's pending local TTS."""
    state = await asyncio.wait_for(bundle.arena.games[game_id].task, 20)
    assert state.status.value == "FINISHED" and not reader.done()
    assert read_snapshot(bundle.database.path, game_id) == saved
