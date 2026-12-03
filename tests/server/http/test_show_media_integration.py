import io
import json
import wave
from dataclasses import replace

from starlette.testclient import TestClient
from tests.server.director.referee_support import AUTH, event
from tests.server.http.show_media_support import (
    append_fact,
    media_payload,
    override,
    raw_events,
    show_harness,
    write_audio,
)

from pkddz.server import LocalResources, MediaRegistry, create_app


def assert_media(client, timeline):
    payload = media_payload(timeline)
    wav = client.get(payload["src"])
    env = client.get(payload["envelope"])
    assert wav.status_code == env.status_code == 200
    assert wav.headers["content-type"] == "audio/wav"
    assert env.headers["content-type"] == "application/json"
    assert env.json() == [0.125] * 4
    assert len(wav.content) > 44
    assert wav.content[:4] == b"RIFF"
    with wave.open(io.BytesIO(wav.content), "rb") as stream:
        assert stream.getnframes() == 640
        assert len(stream.readframes(640)) == 1280
    assert "access-control-allow-origin" not in wav.headers
    return payload


def test_original_g3_real_compile_multirev_full_replacement_and_facts(tmp_path):
    setup = show_harness(tmp_path)
    original = raw_events(setup.config.referee.database)
    path = setup.config.local.overrides / "g_test.json"
    assert not setup.registry.hashes
    assert not list(setup.config.local.audio.iterdir())
    with TestClient(create_app(setup.config), client=("127.0.0.1", 1234)) as client:
        base = client.get("/referee/games/g_test/timeline", headers=AUTH)
        assert base.status_code == 200
        assert base.json()["rev"] == 1
        initial = assert_media(client, base.json())
        original_hashes = setup.registry.hashes
        assert not path.exists()
        first = override(1)
        first["edits"].append({"op": "add_marker", "event_seq": 3, "label": "old"})
        assert client.put(
            "/referee/games/g_test/overrides", headers=AUTH, json=first
        ).json() == {"rev": 2}
        assert_new_media_before_get(client, setup.registry.hashes - original_hashes)
        second = client.get("/referee/games/g_test/timeline", headers=AUTH).json()
        assert second["rev"] == 2
        edited = assert_media(client, second)
        assert edited["src"] != initial["src"]
        assert second["markers"][0]["label"] == "old"
        assert raw_events(setup.config.referee.database) == original
        assert client.put(
            "/referee/games/g_test/overrides",
            headers=AUTH,
            json={"base_rev": 2, "edits": []},
        ).json() == {"rev": 3}
        third = client.get("/referee/games/g_test/timeline", headers=AUTH).json()
        assert third["rev"] == 3
        assert third["clips"] == base.json()["clips"]
        assert third["markers"] == []
        verify_stale_and_refresh(client, setup, path, first, original)


def assert_new_media_before_get(client, new_hashes):
    assert len(new_hashes) == 1
    key = next(iter(new_hashes))
    assert client.get(f"/media/audio/{key}.wav").status_code == 200
    response = client.get(f"/media/audio/{key}.env.json")
    assert response.status_code == 200
    assert response.json() == [0.125] * 4


def verify_stale_and_refresh(client, setup, path, first, original):
    published = path.read_bytes()
    stale = client.put("/referee/games/g_test/overrides", headers=AUTH, json=first)
    assert stale.status_code == 409
    assert path.read_bytes() == published
    assert json.loads(published) == {"base_rev": 2, "edits": []}
    assert raw_events(setup.config.referee.database) == original
    append_fact(
        setup.config.referee.database,
        event("TurnSuspended", {"turn_id": 2, "cause": "manual", "detail": ""}, 5),
    )
    refreshed = client.get("/referee/games/g_test/timeline", headers=AUTH).json()
    assert refreshed["rev"] == 3
    assert max(clip["event_seq"] for clip in refreshed["clips"]) == 5
    overlays = [clip for clip in refreshed["clips"] if clip["track"] == "overlay"]
    assert overlays[-1]["payload"]["status"] == "SUSPENDED"
    assert raw_events(setup.config.referee.database)[:-1] == original
    assert len(raw_events(setup.config.referee.database)) == len(original) + 1


def test_default_app_registries_isolated_explicit_registry_shared_and_seed_compatible(
    tmp_path,
):
    setup = show_harness(tmp_path)
    key = "a" * 64
    # T24 的旧种子 WAV 可以不是新 register 所要求的 PCM 格式。
    (setup.config.local.audio / f"{key}.wav").write_bytes(b"legacy-wave")
    local = LocalResources(
        setup.config.local.overrides, setup.config.local.audio, frozenset((key,))
    )
    config = replace(setup.config, local=local)
    first = create_app(config)
    second = create_app(config)
    apis = [
        route.endpoint.__self__
        for route in first.routes
        if getattr(route, "path", "") == "/media/audio/{audio_hash}.wav"
    ]
    registry = apis[0]._media
    fresh = write_audio(local.audio, "b" * 64)
    registry.register(fresh)
    with TestClient(first, client=("::1", 1)) as client:
        assert client.get(f"/media/audio/{key}.wav").content == b"legacy-wave"
        assert client.get(f"/media/audio/{fresh.wav_path.name}").status_code == 200
    with TestClient(second, client=("127.0.0.1", 1)) as client:
        assert client.get(f"/media/audio/{fresh.wav_path.name}").status_code == 404
    shared = MediaRegistry(local.audio, (key,))
    config = replace(config, local=replace(local, media_registry=shared))
    app1, app2 = create_app(config), create_app(config)
    shared.register(fresh)
    with TestClient(app1, client=("127.0.0.1", 1)) as client:
        assert client.get(f"/media/audio/{fresh.wav_path.name}").status_code == 200
    with TestClient(app2, client=("127.0.0.1", 1)) as client:
        assert client.get(f"/media/audio/{fresh.wav_path.name}").status_code == 200
