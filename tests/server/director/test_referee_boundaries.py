import json
from contextlib import closing
from dataclasses import replace

import pytest
from starlette.testclient import TestClient
from tests.server.director.referee_support import (
    AUDIO_KEY,
    AUTH,
    PLAYER,
    TOKEN,
    events_bytes,
    harness,
    override_document,
)

from pkddz.server.app import create_app
from pkddz.server.director.referee_files import directory, override_lock
from pkddz.server.director.referee_models import RefereeError
from pkddz.store import append_events, open_database


@pytest.fixture
def setup(tmp_path):
    return harness(tmp_path)


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/referee/tracks"),
        ("GET", "/referee/games"),
        ("GET", "/referee/games/g_test"),
        ("GET", "/referee/games/g_test/events"),
        ("POST", "/referee/games/g_test/suspend"),
        ("POST", "/referee/games/g_test/resume"),
        ("GET", "/referee/games/g_test/timeline"),
        ("PUT", "/referee/games/g_test/overrides"),
    ],
)
def test_player_token_never_authorizes_any_referee_route(setup, method, path):
    with TestClient(create_app(setup.config)) as client:
        response = client.request(
            method,
            path,
            headers={"Authorization": f"Bearer {PLAYER}"},
            json=override_document(),
        )
    assert response.status_code == 401


@pytest.mark.parametrize(
    "path",
    [
        "/referee/games?track_id=track&track_id=track",
        "/referee/games/g_test/events?from_seq=1&from_seq=2",
    ],
)
def test_duplicate_pagination_and_track_queries_are_rejected(setup, path):
    with TestClient(create_app(setup.config)) as client:
        assert client.get(path, headers=AUTH).status_code == 422


def test_duplicate_authorization_cannot_choose_referee_credential(setup):
    with TestClient(create_app(setup.config)) as client:
        response = client.get(
            "/referee/tracks",
            headers=[
                ("Authorization", f"Bearer {PLAYER}"),
                ("Authorization", f"Bearer {TOKEN}"),
            ],
        )
    assert response.status_code == 401


def test_missing_database_is_unavailable_and_not_created(setup, tmp_path):
    missing = tmp_path / "missing.sqlite"
    config = replace(
        setup.config, referee=replace(setup.config.referee, database=missing)
    )
    with TestClient(create_app(config)) as client:
        assert client.get("/referee/games/g_test", headers=AUTH).status_code == 503
        assert client.get("/referee/games", headers=AUTH).status_code == 503
    assert not missing.exists()


def test_overrides_lock_conflict_preserves_file_and_event_bytes(setup):
    before = events_bytes(setup.config)
    with (
        directory(setup.config.local.overrides) as descriptor,
        override_lock(descriptor, "g_test"),
        TestClient(create_app(setup.config)) as client,
    ):
        response = client.put(
            "/referee/games/g_test/overrides", json=override_document(), headers=AUTH
        )
    assert response.status_code == 409
    assert not (setup.config.local.overrides / "g_test.json").exists()
    assert events_bytes(setup.config) == before


class FailingUpdate:
    """第二次编译调用拒绝新覆盖，验证原文件保留。"""

    def __init__(self, source):
        """保存旧时间轴响应来源。"""
        self.source = source

    async def read(self, game_id, document):
        """已保存 base_rev=1 可读，更新 base_rev=2 明确失败。"""
        if document is not None and document.base_rev == 2:
            raise RefereeError(503, TOKEN)
        return await self.source.read(game_id, document)


def test_failed_compile_never_replaces_existing_override_or_echoes_secret(setup):
    resources = replace(setup.config.referee, timeline=FailingUpdate(setup.timeline))
    config = replace(setup.config, referee=resources)
    path = config.local.overrides / "g_test.json"
    with TestClient(create_app(config)) as client:
        assert (
            client.put(
                "/referee/games/g_test/overrides",
                json=override_document(),
                headers=AUTH,
            ).status_code
            == 200
        )
        before = path.read_bytes()
        response = client.put(
            "/referee/games/g_test/overrides", json=override_document(2), headers=AUTH
        )
    assert response.status_code == 503 and TOKEN not in response.text
    assert path.read_bytes() == before
    assert json.loads(before)["base_rev"] == 1


def test_track_progress_uses_folded_terminal_event_over_stale_cache(setup):
    raw = {
        "game_id": "g_test",
        "seq": 3,
        "type": "GameForfeited",
        "ts": "2026-11-28T00:00:00Z",
        "game_clock_ms": 0,
        "payload": {
            "fault_seat": 0,
            "fault_agent": "a",
            "cause": "timeout",
            "winner_side": "farmers",
            "scores": [-2, 1, 1],
        },
    }
    with closing(open_database(setup.config.referee.database)) as connection:
        append_events(connection, "g_test", [raw])
    with TestClient(create_app(setup.config)) as client:
        assert client.get("/referee/tracks", headers=AUTH).json()[0]["finished"] == 1
        game = client.get("/referee/games", headers=AUTH).json()[0]
        assert game["status"] == "FORFEITED"
        assert game["result"]["scores"] == [-2, 1, 1]


def test_corrupt_real_event_stream_cannot_be_returned_as_trusted_events(setup):
    raw = {
        "game_id": "g_test",
        "seq": 3,
        "type": "Unknown",
        "ts": "2026-11-28T00:00:00Z",
        "game_clock_ms": 0,
        "payload": {},
    }
    with closing(open_database(setup.config.referee.database)) as connection:
        append_events(connection, "g_test", [raw])
    with TestClient(create_app(setup.config)) as client:
        assert (
            client.get("/referee/games/g_test/events", headers=AUTH).status_code == 503
        )


def test_override_directory_symlink_does_not_escape(setup, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(outside, target_is_directory=True)
    config = replace(setup.config, local=replace(setup.config.local, overrides=alias))
    with TestClient(create_app(config)) as client:
        assert (
            client.put(
                "/referee/games/g_test/overrides",
                json=override_document(),
                headers=AUTH,
            ).status_code
            == 503
        )
    assert list(outside.iterdir()) == []


def test_whitelisted_audio_cannot_read_a_hard_link_to_private_file(setup, tmp_path):
    private = tmp_path / "private"
    private.write_bytes(b"private")
    audio = setup.config.local.audio / f"{AUDIO_KEY}.wav"
    audio.unlink()
    audio.hardlink_to(private)
    with TestClient(create_app(setup.config)) as client:
        assert client.get(f"/media/audio/{AUDIO_KEY}.wav").status_code == 404
