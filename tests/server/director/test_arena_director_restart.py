import pytest
from tests.server.arena_support import client
from tests.server.director.arena_director_support import (
    AUTH,
    assert_media,
    assert_presentations,
    director_game,
    override,
    restart,
)

from pkddz.server.director.referee_store import game_state
from pkddz.store import read_events, read_llm_calls


@pytest.mark.parametrize("phase", ["running", "pause", "stop", "finished"])
@pytest.mark.parametrize("arena_enabled", [False, True])
async def test_director_recovers_from_sqlite_without_arena_memory(
    tmp_path, monkeypatch, phase, *, arena_enabled
):
    async with director_game(tmp_path, monkeypatch, phase) as (original, _, game_id):
        state = original.registry.game(game_id).engine.state
        async with client(original) as http:
            saved = await http.put(
                f"/referee/games/{game_id}/overrides",
                headers=AUTH,
                json=override(state),
            )
        assert saved.status_code == 200 and saved.json() == {"rev": 2}
    replacement, speech = await restart(tmp_path, arena_enabled=arena_enabled)
    try:
        assert replacement.registry._games == {}
        if replacement.arena is not None:
            assert replacement.arena.games == {} and replacement.arena.current is None
        state = game_state(replacement.manifest.database, game_id)
        connection = replacement.database.connection
        facts = read_events(connection, game_id)
        calls = read_llm_calls(connection, game_id)
        async with client(replacement) as http:
            await assert_recovered(http, game_id, state)
            assert speech.calls and all(voice == "" for _, voice in speech.calls)
        assert replacement.registry._games == {}
        assert replacement.registry.active_budget(game_id) is None
        assert read_events(connection, game_id) == facts
        assert read_llm_calls(connection, game_id) == calls
    finally:
        await replacement.close()


async def assert_recovered(http, game_id, state):
    url = f"/referee/games/{game_id}"
    detail = await http.get(url, headers=AUTH)
    assert detail.status_code == 200 and detail.json()["budget"] is None
    assert set(detail.json()["agents"]) == set(state.created.payload.seat_map.values())
    events = await http.get(url + "/events", headers=AUTH)
    assert events.status_code == 200 and len(events.json()) == len(state.events)
    listed = await http.get("/referee/games", headers=AUTH)
    assert listed.status_code == 200
    assert game_id in {record["id"] for record in listed.json()}
    timeline = await http.get(url + "/timeline", headers=AUTH)
    assert timeline.status_code == 200 and timeline.json()["rev"] == 2
    assert_presentations(timeline.json()["seats"])
    await assert_media(http, timeline.json())
    saved = await http.put(
        url + "/overrides",
        headers=AUTH,
        json=override(state, rev=2, text="重启后自由台词"),
    )
    assert saved.status_code == 200 and saved.json() == {"rev": 3}
    updated = await http.get(url + "/timeline", headers=AUTH)
    assert updated.status_code == 200 and updated.json()["rev"] == 3
    assert any(
        clip["payload"].get("text") == "重启后自由台词"
        for clip in updated.json()["clips"]
    )
    await assert_media(http, updated.json())
    assert (await http.get("/referee/games/game", headers=AUTH)).status_code == 200
    assert (
        await http.get("/referee/games/game/timeline", headers=AUTH)
    ).status_code == 200
