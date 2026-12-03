"""Offline SDK assembly proves physical identities across both real modes."""

import json

import httpx2
import pytest
from tests.server.arena_support import FakeDeepSeek, arena_bundle, client
from tests.server.showmatch.showmatch_sdk_support import ScriptedSDK
from tests.server.showmatch.showmatch_support import bundle_at, finish, start

from pkddz.agents.performance import personas


def _assert_requests(requests, mapping=(0, 1, 2), *, enabled=True):
    seen = set()
    for request in requests:
        body = json.loads(request.content)
        observation = _observation(body["messages"])
        seat = observation["my_seat"]
        physical = seat
        if observation.get("seat_space") != "physical":
            physical = mapping[seat]
        system = body["messages"][0]["content"]
        assert (personas.PERSONAS[physical].name in system) == enabled
        assert "reason" not in observation and "taunt" not in observation
        _assert_public_history(observation)
        _assert_no_other_thoughts(body, seat)
        seen.add(physical)
    assert seen == {0, 1, 2}


def _assert_public_history(observation):
    assert all("reason" not in entry for entry in observation.get("history", []))


def _assert_no_other_thoughts(body, seat):
    others = set(range(3)) - {seat}
    text = json.dumps(body, ensure_ascii=False)
    assert all(f"OS-PRIVATE-SEAT-{other}" not in text for other in others)


def _with_reason(request, response):
    body = json.loads(request.content)
    observation = _observation(body["messages"])
    if observation.get("seat_space") == "physical":
        return response
    document = response.json()
    function = document["choices"][0]["message"]["tool_calls"][0]["function"]
    arguments = json.loads(function["arguments"])
    arguments["reason"] = f"OS-PRIVATE-SEAT-{observation['my_seat']}"
    function["arguments"] = json.dumps(arguments)
    return httpx2.Response(200, request=request, json=document)


class DramaticArena(FakeDeepSeek):
    """Inject a unique private OS through the actual offline SDK response."""

    async def handle(self, request):
        """Keep the real Arena provider path and synthetic HTTP transport."""
        return _with_reason(request, await super().handle(request))


class DramaticShowmatch(ScriptedSDK):
    """Exercise the same privacy boundary after physical-seat rotation."""

    async def handle(self, request):
        """Only play submissions gain reasons; bid's strict schema stays intact."""
        return _with_reason(request, await super().handle(request))


def _observation(messages):
    for message in reversed(messages):
        if message["role"] == "user":
            content = json.loads(message["content"])
            if isinstance(content, dict) and "game_id" in content:
                return content
    raise AssertionError("missing public player observation")


@pytest.mark.parametrize("enabled", [True, False])
async def test_arena_persona_assembly_and_live_sidecar(
    tmp_path, monkeypatch, *, enabled
):
    model = DramaticArena()
    bundle, _ = await arena_bundle(
        tmp_path, monkeypatch, fake=model, changes={"personas_enabled": enabled}
    )
    try:
        async with client(bundle) as http:
            response = await http.post(
                "/api/arena/games",
                json={
                    "players": ["deepseek", "deepseek", "deepseek"],
                },
            )
            game_id = response.json()["active_game_id"]
            await bundle.arena.games[game_id].task
            live = (await http.get(f"/api/arena/games/{game_id}/live")).json()
        _assert_requests(model.requests, enabled=enabled)
        assert live["drama_cues"]
        assert live["drama_cues"][0]["taunt"] == "合成模型自由台词"
        assert "drama_cues" not in live["timeline"]
    finally:
        await bundle.close()


async def test_showmatch_keeps_persona_after_landlord_rotation(tmp_path, monkeypatch):
    model = DramaticShowmatch(landlord=2)
    bundle, _ = await bundle_at(tmp_path, monkeypatch, model=model)
    try:
        created = await start(bundle)
        game = await finish(bundle, created.game_id)
        mapping = game.bid.state.engine_to_physical
        assert mapping is not None and mapping[0] == 2
        _assert_requests(model.requests, mapping)
        play = [
            _observation(json.loads(req.content)["messages"]) for req in model.requests
        ]
        assert any(item.get("seat_space") != "physical" for item in play)
        async with client(bundle) as http:
            live = (
                await http.get(f"/api/showmatch/games/{created.game_id}/live")
            ).json()
        cue = live["drama_cues"][0]
        assert cue["seat"] == 2 and cue["persona_name"] == personas.PERSONAS[2].name
        assert cue["reason"] == "OS-PRIVATE-SEAT-0"
    finally:
        await bundle.close()
