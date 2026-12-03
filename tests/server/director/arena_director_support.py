"""Director/Arena 的本地事实、确定性活动边界和重启夹具。"""

import asyncio
import json
from contextlib import asynccontextmanager

from tests.server.arena_support import (
    BOT_PLAYERS,
    LocalSpeech,
    arena_bundle,
    client,
)
from tests.server.bootstrap.serve_support import REFEREE, seats, write_manifest

from pkddz.server.bootstrap.serve_config import load_manifest
from pkddz.server.providers.arena_provider import BotProvider
from pkddz.server.serve import ServeDependencies, create_serve_app

AUTH = {"Authorization": f"Bearer {REFEREE}"}


@asynccontextmanager
async def director_game(tmp_path, monkeypatch, phase):
    ready, release = asyncio.Event(), asyncio.Event()
    calls = []
    complete = BotProvider.complete

    async def gated(provider, request):
        if calls:
            ready.set()
            await release.wait()
        calls.append(request)
        return await complete(provider, request)

    monkeypatch.setattr(BotProvider, "complete", gated)
    bundle, speech = await arena_bundle(tmp_path, monkeypatch)
    try:
        async with client(bundle) as http:
            result = await http.post(
                "/api/arena/games", json={"players": BOT_PLAYERS, "seed": 60}
            )
        assert result.status_code == 201, result.text
        game_id = result.json()["active_game_id"]
        await asyncio.wait_for(ready.wait(), 5)
        if phase == "finished":
            release.set()
            await bundle.arena.games[game_id].task
        if phase in ("pause", "stop"):
            await bundle.arena.control(game_id, phase)
        yield bundle, speech, game_id
    finally:
        release.set()
        await bundle.close()


async def restart(tmp_path, *, arena_enabled, local=None):
    path = tmp_path / "serve.json"
    document = json.loads(path.read_text())
    document["seats"] = {"games": [{"game_id": "game", "seats": seats()}]}
    if not arena_enabled:
        document.pop("arena")
    if local is None:
        local = LocalSpeech(tmp_path)
    bundle = create_serve_app(
        load_manifest(write_manifest(path, document)),
        REFEREE,
        dependencies=ServeDependencies(tts=local),
    )
    await bundle.start()
    return bundle, local


def override(state, rev=1, text="Director 自由台词"):
    action = next(event for event in state.events if event.type == "ActionPlayed")
    return {
        "base_rev": rev,
        "edits": [{"op": "set_taunt", "event_seq": action.seq, "text": text}],
    }


def assert_presentations(value):
    assert [seat["display_name"] for seat in value] == [
        "Greedy Bot",
        "Random Bot",
        "Greedy Bot",
    ]
    assert [seat["agent_id"] for seat in value] == [
        f"arena-{index}-{kind}" for index, kind in enumerate(BOT_PLAYERS)
    ]
    assert all(seat["character"] == "local" and seat["voice"] == "" for seat in value)


async def assert_media(http, timeline):
    audio = next(
        clip["payload"]
        for clip in timeline["clips"]
        if clip["track"].startswith("audio:")
    )
    wav = await http.get(audio["src"])
    envelope = await http.get(audio["envelope"])
    assert wav.status_code == envelope.status_code == 200
    assert wav.content.startswith(b"RIFF") and envelope.json()
    return audio["src"]
