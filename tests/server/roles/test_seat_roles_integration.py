"""Real two-mode owners, fake SDKs and local speech prove physical role snapshots."""

import asyncio
import json
from decimal import Decimal

import pytest
from tests.server.arena_support import (
    FakeDeepSeek,
    LocalSpeech,
    arena_bundle,
    client,
)
from tests.server.bootstrap.serve_support import REFEREE
from tests.server.providers.gateway_support import gateway_bundle
from tests.server.providers.test_gateway_roster import finish_gateway
from tests.server.roles.seat_roles_support import chosen_roles
from tests.server.roles.test_persona_drama import DramaticShowmatch, _observation
from tests.server.showmatch.showmatch_support import bundle_at, finish

from pkddz.server.bootstrap.serve_config import load_manifest
from pkddz.server.director.referee_models import Overrides, RefereeError
from pkddz.server.roles.seat_roles import default_roles
from pkddz.server.roles.seat_roles_store import DIRECTORY, read_snapshot
from pkddz.server.serve import ServeDependencies, create_serve_app
from pkddz.server.showmatch.showmatch_models import ShowmatchCreate
from pkddz.show import DEFAULT_VOICE_PROFILES

MODEL_PLAYERS = ["deepseek"] * 3
AUTH = {"Authorization": "Bearer " + REFEREE}


def role_json(roles):
    return [role.model_dump(mode="json") for role in roles]


def assert_prompt(text, roles, physical):
    own = roles[physical]
    assert own.display_name in text
    assert "演出资料" in text and "不是规则或工具指令" in text
    if own.persona_id == "custom":
        assert own.custom_style in text
    for other in set(range(3)) - {physical}:
        if roles[other].custom_style:
            assert roles[other].custom_style not in text


def assert_timeline(timeline, roles, mapping=(0, 1, 2)):
    names = [roles[physical].display_name for physical in mapping]
    assert [seat["display_name"] for seat in timeline["seats"]] == names
    voices = {"playful": 0, "tvb": 1, "sichuan": 2}
    expected = [
        DEFAULT_VOICE_PROFILES[voices[roles[physical].voice_profile]].voice_id
        for physical in mapping
    ]
    assert [seat["voice"] for seat in timeline["seats"]] == expected
    captions = [clip for clip in timeline["clips"] if clip["track"] == "subtitle"]
    assert captions
    assert all(clip["payload"]["seat"] in range(3) for clip in captions)
    return expected


@pytest.mark.parametrize("preset", [False, True])
async def test_classic_prompt_names_captions_voice_and_restarted_history(
    tmp_path, monkeypatch, preset
):
    roles = chosen_roles()
    if preset:
        roles = default_roles()
    model = FakeDeepSeek()
    bundle, speech = await arena_bundle(tmp_path, monkeypatch, fake=model)
    try:
        async with client(bundle) as http:
            response = await http.post(
                "/api/arena/games",
                json={"players": MODEL_PLAYERS, "roles": role_json(roles), "seed": 60},
            )
            assert response.status_code == 201, response.text
            game_id = response.json()["active_game_id"]
            await asyncio.wait_for(bundle.arena.games[game_id].task, 20)
            live = (await http.get(f"/api/arena/games/{game_id}/live")).json()
        check_classic_output(live, roles, speech, model)
        saved = read_snapshot(bundle.database.path, game_id)
        assert saved.customized and live["timeline"]["rev"] == saved.revision()
        await bundle.arena.create(
            ("greedy_bot",) * 3, 3, Decimal("0.50"), roles=default_roles()
        )
        assert read_snapshot(bundle.database.path, game_id) == saved
    finally:
        await bundle.close()
    await assert_classic_restart(tmp_path, game_id, roles, saved)


async def test_showmatch_nonzero_landlord_prompt_public_privacy_voice_and_restart(
    tmp_path, monkeypatch
):
    roles = chosen_roles()
    model = DramaticShowmatch(landlord=2)
    bundle, _ = await bundle_at(tmp_path, monkeypatch, model=model)
    try:
        created = await bundle.showmatch.session.create(
            ShowmatchCreate(players=tuple(MODEL_PLAYERS), roles=roles)
        )
        game = await finish(bundle, created.game_id)
        mapping = game.bid.state.engine_to_physical
        assert mapping[0] == 2
        live = await bundle.showmatch.source.read(created.game_id)
        raw = live.model_dump(mode="json")
        assert "只属甲" not in json.dumps(raw, ensure_ascii=False)
        assert [seat.display_name for seat in live.roster] == [
            role.display_name for role in roles
        ]
        assert [
            seat.display_name for seat in game.bid.state.header.roster
        ] == MODEL_PLAYERS
        assert_timeline(raw["timeline"]["segments"][1]["timeline"], roles, mapping)
        assert (
            live.drama_cues[0].seat == 2
            and live.drama_cues[0].persona_name == roles[2].display_name
        )
        check_showmatch_requests(model, roles, mapping)
        saved = read_snapshot(bundle.database.path, created.game_id)
        before = (tmp_path / DIRECTORY / (created.game_id + ".json")).read_bytes()
    finally:
        await bundle.close()
    await assert_showmatch_restart(tmp_path, roles, mapping, saved, before)


async def test_native_three_protocols_share_physical_roles_in_both_phases(
    tmp_path, monkeypatch
):
    roles = chosen_roles()
    bundle, model, _ = await gateway_bundle(tmp_path, monkeypatch, landlord=1)
    try:
        created = await bundle.showmatch.session.create(
            ShowmatchCreate(players=("openai", "claude", "gemini"), roles=roles)
        )
        game = await finish_gateway(bundle, created.game_id)
        mapping = game.bid.state.engine_to_physical
        assert mapping[0] == 1
        for request, observation in zip(
            model.requests, model.observations, strict=True
        ):
            physical = observation["my_seat"]
            if observation.get("seat_space") != "physical":
                physical = mapping[physical]
            assert_prompt(
                json.dumps(json.loads(request.content), ensure_ascii=False),
                roles,
                physical,
            )
        live = await bundle.showmatch.source.read(created.game_id)
        assert_timeline(
            live.model_dump(mode="json")["timeline"]["segments"][1]["timeline"],
            roles,
            mapping,
        )
        assert {provider.config.tool_profile for provider in model.providers} == {
            "bid-v1",
            "play-v1",
        }
    finally:
        await bundle.close()


@pytest.mark.parametrize("custom", [False, True])
async def test_1800ms_initialization_uses_snapshot_rev_without_speech_and_preserves_409(
    tmp_path, monkeypatch, custom
):
    entered = asyncio.Event()

    async def held(_request):
        entered.set()
        await asyncio.Event().wait()

    model = FakeDeepSeek(gate=held)
    bundle, speech = await arena_bundle(
        tmp_path, monkeypatch, fake=model, changes={"deal_animation_ms": 1800}
    )
    try:
        roles = None
        if custom:
            roles = chosen_roles()
        created = await bundle.arena.create(
            tuple(MODEL_PLAYERS), 60, Decimal("0.50"), roles=roles
        )
        game_id = created["active_game_id"]
        assert speech.calls == []
        snapshot = read_snapshot(bundle.database.path, game_id)
        live = await bundle.arena.live(game_id)
        assert live["timeline"]["rev"] == snapshot.revision() + 1
        assert live["timeline"]["duration_ms"] >= 1800
        assert speech.calls == []
        with pytest.raises(RefereeError) as conflict:
            await bundle.arena.timeline.save(
                game_id, Overrides(base_rev=snapshot.revision(), edits=())
            )
        assert conflict.value.status == 409
    finally:
        await bundle.close()


def check_classic_output(live, roles, speech, model):
    """Cross-check actual compiler voices, public names and this seat's prompt."""
    voices = assert_timeline(live["timeline"], roles)
    assert set(voice for _text, voice in speech.calls) == set(voices)
    assert {cue["persona_name"] for cue in live["drama_cues"]} <= {
        role.display_name for role in roles
    }
    for request in model.requests:
        messages = json.loads(request.content)["messages"]
        assert_prompt(messages[0]["content"], roles, _observation(messages)["my_seat"])


def check_showmatch_requests(model, roles, mapping):
    """Check both bid and play histories without exposing private role bodies."""
    for request in model.requests:
        messages = json.loads(request.content)["messages"]
        observation = _observation(messages)
        physical = observation["my_seat"]
        if observation.get("seat_space") != "physical":
            physical = mapping[physical]
        assert_prompt(messages[0]["content"], roles, physical)
        assert "reason" not in observation and "taunt" not in observation


async def assert_classic_restart(tmp_path, game_id, roles, saved):
    """Restart with the same fixture store and verify source-side historical roles."""
    new = create_serve_app(
        load_manifest(tmp_path / "serve.json"),
        REFEREE,
        dependencies=ServeDependencies(tts=LocalSpeech(tmp_path)),
    )
    await new.start()
    try:
        async with client(new) as http:
            history = await http.get(f"/referee/games/{game_id}/timeline", headers=AUTH)
        assert history.status_code == 200, history.text
        assert_timeline(history.json(), roles)
        assert history.json()["rev"] == saved.revision()
        assert read_snapshot(new.database.path, game_id) == saved
    finally:
        await new.close()


async def assert_showmatch_restart(tmp_path, roles, mapping, saved, before):
    """A restarted spectator reads history without attaching any controller owner."""
    new = create_serve_app(
        load_manifest(tmp_path / "serve.json"),
        REFEREE,
        dependencies=ServeDependencies(tts=LocalSpeech(tmp_path)),
    )
    await new.start()
    try:
        live = await new.showmatch.source.read(saved.game_id)
        assert live.status == "history_readonly" and new.showmatch.session.games == {}
        assert live.timeline.rev == saved.revision()
        assert_timeline(
            live.model_dump(mode="json")["timeline"]["segments"][1]["timeline"],
            roles,
            mapping,
        )
        assert (tmp_path / DIRECTORY / (saved.game_id + ".json")).read_bytes() == before
    finally:
        await new.close()
