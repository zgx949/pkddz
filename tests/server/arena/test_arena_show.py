from dataclasses import replace
from itertools import product

import pytest
from tests.agents.tooling.tool_support import initial_events
from tests.server.arena_support import LocalSpeech, client
from tests.server.bootstrap.serve_support import REFEREE, fixture_manifest
from tests.server.director.arena_director_support import AUTH, director_game

from pkddz.engine import fold
from pkddz.server.arena import arena_show
from pkddz.server.arena.arena_show import TimelineSpeech, arena_presentations
from pkddz.server.bootstrap.serve_config import SeatConfig, load_manifest
from pkddz.server.serve import create_serve_app

KINDS = ("deepseek", "greedy_bot", "random_bot")


@pytest.mark.parametrize("players", tuple(product(KINDS, repeat=3)))
def test_persisted_seat_identity_recovers_all_supported_players(players):
    seat_map = {str(seat): f"arena-{seat}-{kind}" for seat, kind in enumerate(players)}
    presentations = arena_presentations("arena-persisted", seat_map)
    assert presentations is not None
    assert [item.agent_id for item in presentations] == list(seat_map.values())
    assert [item.display_name for item in presentations] == [
        {
            "deepseek": "DeepSeek",
            "greedy_bot": "Greedy Bot",
            "random_bot": "Random Bot",
        }[kind]
        for kind in players
    ]


@pytest.mark.parametrize(
    "seat_map",
    [
        {},
        {"0": "arena-0-greedy_bot"},
        {"0": "arena-0-unknown", "1": "arena-1-greedy_bot", "2": "arena-2-random_bot"},
        {
            "0": "arena-1-greedy_bot",
            "1": "arena-1-greedy_bot",
            "2": "arena-2-random_bot",
        },
        {"0": "agent0", "1": "agent1", "2": "agent2"},
    ],
)
def test_arena_prefix_cannot_replace_missing_or_invalid_static_config(seat_map):
    assert arena_presentations("arena-invalid", seat_map) is None


def test_explicit_static_presentations_and_provider_take_priority(tmp_path):
    state = fold(initial_events())
    seat_map = {str(seat): f"arena-{seat}-deepseek" for seat in range(3)}
    dynamic = arena_presentations("arena-static", seat_map)
    assert dynamic is not None
    explicit = tuple(item.model_copy(update={"voice": "offline"}) for item in dynamic)
    config = SeatConfig.model_validate(
        {"games": [{"game_id": "arena-static", "seats": explicit}]}
    )
    assert config.for_game("arena-static", seat_map) == explicit
    static, local = LocalSpeech(tmp_path), LocalSpeech(tmp_path)
    speech = TimelineSpeech(static, local, tmp_path, ("arena-static",))
    created = state.created.model_copy(update={"game_id": "arena-static"})
    payload = created.payload.model_copy(update={"seat_map": seat_map})
    historical = replace(state, created=created.model_copy(update={"payload": payload}))
    assert speech.select(historical) is static
    assert config.for_game("arena-static") == explicit
    assert arena_presentations("static", seat_map) is None


async def test_default_dynamic_tts_is_local_while_static_keeps_manifest_recordings(
    tmp_path, monkeypatch
):
    async with director_game(tmp_path, monkeypatch, "pause") as (_, _, game_id):
        pass
    local = LocalSpeech(tmp_path)
    selected = []

    def macos(directory):
        selected.append(directory)
        return local

    monkeypatch.setattr(arena_show, "MacOSSayProvider", macos)
    bundle = create_serve_app(load_manifest(tmp_path / "serve.json"), REFEREE)
    await bundle.start()
    try:
        async with client(bundle) as http:
            static = await http.get("/referee/games/game/timeline", headers=AUTH)
            assert static.status_code == 200 and local.calls == []
            dynamic = await http.get(f"/referee/games/{game_id}/timeline", headers=AUTH)
            assert dynamic.status_code == 200 and local.calls
            assert all(voice == "" for _, voice in local.calls)
        assert selected == [tmp_path / "audio"]
    finally:
        await bundle.close()


async def test_static_only_serve_never_synthesizes_with_local_fallback(
    tmp_path, monkeypatch
):
    path, _ = fixture_manifest(tmp_path)
    monkeypatch.setattr(arena_show.MacOSSayProvider, "synthesize", forbidden)
    bundle = create_serve_app(load_manifest(path), REFEREE)
    await bundle.start()
    try:
        async with client(bundle) as http:
            response = await http.get("/referee/games/game/timeline", headers=AUTH)
        assert response.status_code == 200 and bundle.arena is None
    finally:
        await bundle.close()


async def forbidden(*_args):
    raise AssertionError("static manifest must keep its explicit recordings")
