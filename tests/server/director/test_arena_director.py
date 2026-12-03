import pytest
from tests.server.arena_support import client
from tests.server.director.arena_director_support import (
    AUTH,
    assert_media,
    assert_presentations,
    director_game,
    override,
)

from pkddz.engine import GameStatus
from pkddz.store import read_events, read_llm_calls
from pkddz.tts import TTSError


@pytest.mark.parametrize("phase", ["running", "pause", "stop", "finished"])
async def test_director_dynamic_detail_timeline_override_and_shared_cache(
    tmp_path, monkeypatch, phase
):
    async with director_game(tmp_path, monkeypatch, phase) as (bundle, speech, game_id):
        runtime = bundle.registry.game(game_id)
        before = read_events(bundle.database.connection, game_id)
        calls = read_llm_calls(bundle.database.connection, game_id)
        budget = bundle.registry.active_budget(game_id)
        async with client(bundle) as http:
            url = f"/referee/games/{game_id}"
            detail = await http.get(url, headers=AUTH)
            assert detail.status_code == 200, detail.text
            assert detail.json()["status"] == runtime.engine.state.status.value
            assert_agents(detail.json()["agents"])
            timeline = await http.get(url + "/timeline", headers=AUTH)
            assert timeline.status_code == 200, timeline.text
            base = timeline.json()
            assert_presentations(base["seats"])
            assert_deal_immediate(base)
            await assert_media(http, base)
            synthesized = len(speech.calls)
            live = await http.get(f"/api/arena/games/{game_id}/live")
            assert live.status_code == 200 and live.json()["timeline"] == base
            assert len(speech.calls) == synthesized
            await assert_edits(http, url, runtime.engine.state, base)
        assert read_events(bundle.database.connection, game_id) == before
        assert read_llm_calls(bundle.database.connection, game_id) == calls
        assert bundle.registry.active_budget(game_id) == budget


def assert_agents(agents):
    assert_presentations([{"agent_id": key, **value} for key, value in agents.items()])


def assert_deal_immediate(timeline):
    dealt = [clip for clip in timeline["clips"] if clip["event_seq"] == 1]
    assert dealt and all(clip["start_ms"] == 0 for clip in dealt)
    assert all(clip["duration_ms"] == 0 for clip in dealt)


async def assert_edits(http, url, state, base):
    document = override(state)
    saved = await http.put(url + "/overrides", headers=AUTH, json=document)
    assert saved.status_code == 200 and saved.json() == {"rev": 2}
    edited = await http.get(url + "/timeline", headers=AUTH)
    assert edited.status_code == 200 and edited.json()["rev"] == 2
    assert any(
        clip["payload"].get("text") == "Director 自由台词"
        for clip in edited.json()["clips"]
    )
    await assert_media(http, edited.json())
    assert (
        await http.put(url + "/overrides", headers=AUTH, json=document)
    ).status_code == 409
    restored = await http.put(
        url + "/overrides", headers=AUTH, json={"base_rev": 2, "edits": []}
    )
    assert restored.status_code == 200 and restored.json() == {"rev": 3}
    assert (await http.get(url + "/timeline", headers=AUTH)).json()["clips"] == (
        base["clips"]
    )


async def test_dynamic_director_auth_unknown_games_and_arena_same_origin(
    tmp_path, monkeypatch
):
    async with (
        director_game(tmp_path, monkeypatch, "pause") as (bundle, _, game_id),
        client(bundle) as http,
    ):
        url = f"/referee/games/{game_id}"
        await assert_auth(http, url)
        await assert_unknown(http)
        forbidden = await http.post(
            f"/api/arena/games/{game_id}/resume",
            json={},
            headers={"Origin": "https://outside.invalid"},
        )
        assert forbidden.status_code == 403
        state = bundle.registry.game(game_id).engine.state
        assert state.status == GameStatus.SUSPENDED


async def assert_auth(http, url):
    for headers in ({}, {"Authorization": "Bearer wrong"}):
        await assert_no_auth(http, url, headers)
    valid = await http.get(url, headers=AUTH)
    assert valid.status_code == 200
    duplicate = [("Authorization", AUTH["Authorization"])] * 2
    assert (await http.get(url, headers=duplicate)).status_code == 401


async def assert_no_auth(http, url, headers):
    for suffix in ("", "/events", "/timeline"):
        assert (await http.get(url + suffix, headers=headers)).status_code == 401
    assert (
        await http.put(
            url + "/overrides", headers=headers, json={"base_rev": 1, "edits": []}
        )
    ).status_code == 401


async def assert_unknown(http):
    url = "/referee/games/arena-missing"
    for suffix in ("", "/events", "/timeline"):
        assert (await http.get(url + suffix, headers=AUTH)).status_code == 404
    assert (
        await http.put(
            url + "/overrides", headers=AUTH, json={"base_rev": 1, "edits": []}
        )
    ).status_code == 404


async def test_local_speech_failure_does_not_publish_override(tmp_path, monkeypatch):
    async with director_game(tmp_path, monkeypatch, "pause") as (
        bundle,
        speech,
        game_id,
    ):
        original = speech.synthesize

        async def fail(text, voice):
            if text == "private-failure":
                raise TTSError("private-failure")
            return await original(text, voice)

        monkeypatch.setattr(speech, "synthesize", fail)
        state = bundle.registry.game(game_id).engine.state
        async with client(bundle) as http:
            response = await http.put(
                f"/referee/games/{game_id}/overrides",
                headers=AUTH,
                json=override(state, text="private-failure"),
            )
        assert response.status_code == 503
        assert response.json() == {"detail": "Resource unavailable"}
        assert not (tmp_path / "overrides" / f"{game_id}.json").exists()
