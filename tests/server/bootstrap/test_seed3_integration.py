import asyncio
from dataclasses import replace

import pytest
from pydantic import TypeAdapter, ValidationError
from tests.agents.tooling.tool_support import Clock
from tests.server.arena_support import BOT_PLAYERS, client
from tests.server.bootstrap.serve_support import (
    REFEREE,
    fixture_manifest,
    write_manifest,
)
from tests.server.showmatch.showmatch_support import BOTS, finish, start
from tests.show.showmatch_fixtures import BidTable
from tests.tts.seed3_support import Transport

from pkddz.engine import Event
from pkddz.server.arena.arena_config import CachedSpeech, read_credential
from pkddz.server.arena.arena_show import arena_presentations
from pkddz.server.bootstrap import tts_config
from pkddz.server.bootstrap.serve_config import load_manifest
from pkddz.server.bootstrap.tts_config import TTSConfig
from pkddz.server.serve import ServeDependencies, create_serve_app
from pkddz.server.show_source import _CollectingTTSProvider
from pkddz.server.showmatch import showmatch_bridge
from pkddz.server.showmatch.live.showmatch_runtime import ShowmatchClock, ShowmatchGame
from pkddz.server.showmatch.showmatch_history import presentations, read_facts
from pkddz.server.showmatch.showmatch_source import CollectingSpeech
from pkddz.show import (
    DEFAULT_VOICE_PROFILES,
    ShowmatchCompileInput,
    compile_showmatch_timeline,
)
from pkddz.store import open_database, read_events, read_game
from pkddz.tts import SpeechRequest, TTSError, VolcengineSeed3Provider

KEY = "synthetic-seed3-integration-only"
VOICES = dict(enumerate(profile.voice_id for profile in DEFAULT_VOICE_PROFILES))


async def cloud_bundle(tmp_path, monkeypatch, transport):
    path, document = fixture_manifest(tmp_path)
    (tmp_path / "journals").mkdir()
    document["arena"] = {"ledger_path": "ledger.json", "api_key_env": "SEED3_NO_MODEL"}
    document["showmatch"] = {"journal_dir": "journals"}
    document["tts"] = {"mode": "volcengine_seed3", "api_key_env": "SEED3_TEST_KEY"}
    monkeypatch.delenv("SEED3_NO_MODEL", raising=False)
    monkeypatch.setenv("SEED3_TEST_KEY", KEY)

    def provider(directory, key, **settings):
        return VolcengineSeed3Provider(directory, key, transport=transport, **settings)

    monkeypatch.setattr(tts_config, "VolcengineSeed3Provider", provider)
    bundle = create_serve_app(
        load_manifest(write_manifest(path, document)),
        REFEREE,
        dependencies=ServeDependencies(clock=Clock()),
    )
    await bundle.start()
    return bundle


async def test_both_modes_share_cloud_instance_and_close_it(tmp_path, monkeypatch):
    transport = Transport()
    bundle = await cloud_bundle(tmp_path, monkeypatch, transport)
    provider = bundle._owned_tts
    assert bundle.showmatch.source.resources.provider is provider
    assert bundle.arena.timeline._source.source._tts.provider is provider
    try:
        await provider.synthesize("测试", VOICES[0])
        assert len(transport.requests) == 1
    finally:
        await bundle.close()
    with pytest.raises(TTSError):
        await provider.synthesize("测试", VOICES[0])


@pytest.mark.parametrize("status", [200, 503])
async def test_classic_live_cloud_failure_is_not_503(tmp_path, monkeypatch, status):
    bundle = await cloud_bundle(tmp_path, monkeypatch, Transport(status=status))
    try:
        created = await bundle.arena.create(
            tuple(BOT_PLAYERS), 7, bundle.arena.config.game_cap_usd
        )
        game_id = created["active_game_id"]
        game = bundle.arena.games[game_id]
        await asyncio.wait_for(asyncio.shield(game.task), 20)
        async with client(bundle) as http:
            result = await http.get(f"/api/arena/games/{game_id}/live")
        assert result.status_code == 200
        timeline = result.json()["timeline"]
        assert [seat["voice"] for seat in timeline["seats"]] == list(VOICES.values())
        assert any(clip["track"].startswith("anim:") for clip in timeline["clips"])
        assert any(clip["track"] == "subtitle" for clip in timeline["clips"])
        assert (
            any(clip["track"].startswith("audio:") for clip in timeline["clips"])
        ) == (status == 200)
        assert "本地策略出牌" not in str(timeline)
    finally:
        await bundle.close()


async def test_showmatch_live_failure_preserves_timeline_and_physical_voices(
    tmp_path, monkeypatch
):
    bundle = await cloud_bundle(tmp_path, monkeypatch, Transport(status=503))
    try:
        result = await start(bundle, players=BOTS)
        await finish(bundle, result.game_id)
        live = await bundle.showmatch.source.read(result.game_id)
        assert live.status == "finished" and live.error is None
        play = live.timeline.segments[1]
        assert [seat.voice for seat in play.timeline.seats] == [
            VOICES[index] for index in play.engine_to_physical
        ]
        assert any(clip.track == "subtitle" for clip in play.timeline.clips)
        facts = read_facts(
            bundle.database.path, bundle.showmatch.config, result.game_id
        )
        history = presentations(bundle.showmatch.config, facts.game, VOICES)
        assert history == play.timeline.seats
    finally:
        await bundle.close()


def _lock_landlord(table, landlord):
    while table.game.state.status == "ACTIVE":
        state = table.game.state
        action = "no_rob"
        if state.phase == "call":
            action = "no_call"
            if state.actor_seat == landlord:
                action = "call"
        response = table.game.submit(
            state.actor_seat,
            {
                "decision_id": state.decision_id,
                "request_id": f"r{state.decision_id}",
                "action": action,
            },
            table.stamp(),
        )
        assert response["ok"]
    assert table.game.state.landlord_physical_seat == landlord


@pytest.mark.parametrize("landlord", [0, 1, 2])
async def test_each_landlord_keeps_physical_voice_identity(tmp_path, landlord):
    table = BidTable(tmp_path / "showmatch-fixture.json")
    connection = open_database(tmp_path / "canonical.sqlite")
    try:
        _lock_landlord(table, landlord)
        game = ShowmatchGame(
            table.owner, ShowmatchClock(table.clock, lambda: table.stamp().ts)
        )
        showmatch_bridge.attach_play(game, connection)
        events = TypeAdapter(tuple[Event, ...]).validate_python(
            read_events(connection, game.game_id)
        )
        facts = ShowmatchCompileInput(
            table.owner.journal, read_game(connection, game.game_id), events
        )
        timeline = await compile_showmatch_timeline(facts, None, seat_voices=VOICES)
        play = timeline.segments[1]
        assert play.engine_to_physical[0] == landlord
        assert [seat.voice for seat in play.timeline.seats] == [
            VOICES[physical] for physical in play.engine_to_physical
        ]
    finally:
        connection.close()
        table.close()


def test_classic_seats_and_default_profiles():
    seats = arena_presentations(
        "arena-example",
        {
            "0": "arena-0-greedy_bot",
            "1": "arena-1-random_bot",
            "2": "arena-2-deepseek",
        },
        VOICES,
    )
    assert [seat.voice for seat in seats] == list(VOICES.values())
    assert TTSConfig(mode="volcengine_seed3").voices() == VOICES


def test_explicit_private_credential_file_and_no_ambient_fallback(
    tmp_path, monkeypatch
):
    path = tmp_path / "synthetic-credential.txt"
    path.write_text("SEED3_TEST_KEY=synthetic-file-value\nOTHER=ignored\n")
    path.chmod(0o600)
    config = TTSConfig(
        mode="volcengine_seed3", api_key_env="SEED3_TEST_KEY", env_file=path
    )
    monkeypatch.setenv("SEED3_TEST_KEY", "synthetic-ambient-value")
    assert read_credential(config) == "synthetic-file-value"
    path.unlink()
    assert read_credential(config) is None
    with pytest.raises(ValidationError):
        TTSConfig.model_validate({"mode": "volcengine_seed3", "api_key": KEY})


async def test_collecting_wrappers_preserve_complete_request(tmp_path):
    transport = Transport()
    provider = VolcengineSeed3Provider(tmp_path, KEY, transport=transport)
    collecting = CollectingSpeech(CachedSpeech(provider))
    outer = _CollectingTTSProvider(collecting)
    request = SpeechRequest("三", VOICES[0], "[happy]三")
    first = await outer.synthesize_expressive(request)
    second = await outer.synthesize_expressive(
        replace(request, tagged_text="[angry]三")
    )
    assert first.wav_path != second.wav_path
    assert await outer.synthesize_expressive(request) == first
    assert len(transport.requests) == 2
    assert collecting.audios == outer.audios == [first, second, first]
    await provider.aclose()
