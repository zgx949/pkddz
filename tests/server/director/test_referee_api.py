import json
import sqlite3
from dataclasses import replace

import pytest
from fastapi import APIRouter
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.testclient import TestClient
from tests.server.director.referee_support import (
    AUDIO_KEY,
    AUTH,
    PLAYER,
    SECRET,
    TOKEN,
    events_bytes,
    harness,
    override_document,
)

from pkddz.server.app import AppExtensions, create_app
from pkddz.server.director.referee_models import RefereeAuth


@pytest.fixture
def setup(tmp_path):
    return harness(tmp_path)


@pytest.mark.parametrize(
    "authorization", [None, "Bearer", "Basic bad", f"Bearer {PLAYER}", "Bearer bad"]
)
def test_auth_is_independent_and_no_secret_echo(setup, authorization):
    headers = {}
    if authorization is not None:
        headers["Authorization"] = authorization
    with TestClient(create_app(setup.config)) as client:
        response = client.get("/referee/games/g_test", headers=headers)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert TOKEN not in response.text and PLAYER not in response.text


def test_tracks_games_fold_view_events_and_redaction(setup):
    with TestClient(create_app(setup.config)) as client:
        tracks = client.get("/referee/tracks", headers=AUTH)
        games = client.get("/referee/games?track_id=track", headers=AUTH)
        view = client.get("/referee/games/g_test", headers=AUTH)
        events = client.get("/referee/games/g_test/events?from_seq=1", headers=AUTH)
    assert tracks.json() == [
        {"id": "track", "name": "Offline", "total": 1, "finished": 0}
    ]
    assert games.json()[0]["status"] == "PLAYING"  # store cache intentionally CREATED
    assert view.json()["hands"]["2"] == list(range(37, 54))
    assert view.json()["bottom_cards"] == [17, 18, 19]
    assert view.json()["budget"]["queries_left"] == 7
    assert "api_key" not in view.json()["agents"]["a"]
    assert SECRET not in view.text and TOKEN not in view.text
    assert [item["seq"] for item in events.json()] == [1, 2]


@pytest.mark.parametrize(
    "path,status",
    [
        ("/referee/games/missing", 404),
        ("/referee/games?track_id=missing", 404),
        ("/referee/games?track_id=..", 422),
        ("/referee/games/..bad", 422),
        ("/referee/games/g_test/events?from_seq=-1", 422),
        ("/referee/games/g_test/events?from_seq=nope", 422),
        ("/referee/games/g_test/events?from_seq=1.5", 422),
        ("/referee/games/missing/events", 404),
        ("/referee/games/missing/timeline", 404),
    ],
)
def test_resource_and_cursor_errors(setup, path, status):
    with TestClient(create_app(setup.config)) as client:
        assert client.get(path, headers=AUTH).status_code == status


def test_cursor_past_end_and_suspend_resume_are_real_and_idempotent(setup):
    with TestClient(create_app(setup.config)) as client:
        assert (
            client.get("/referee/games/g_test/events?from_seq=99", headers=AUTH).json()
            == []
        )
        assert (
            client.post("/referee/games/g_test/suspend", headers=AUTH).json()["status"]
            == "SUSPENDED"
        )
        assert (
            client.post("/referee/games/g_test/suspend", headers=AUTH).status_code
            == 200
        )
        assert (
            client.post("/referee/games/g_test/resume", headers=AUTH).json()["status"]
            == "PLAYING"
        )
        assert (
            client.post("/referee/games/g_test/resume", headers=AUTH).status_code == 200
        )
        events = client.get(
            "/referee/games/g_test/events?from_seq=3", headers=AUTH
        ).json()
    assert [item["type"] for item in events] == ["TurnSuspended", "TurnResumed"]
    assert events[0]["payload"]["cause"] == "manual"
    assert events[1]["payload"]["turn_id"] == 1


def test_overrides_atomic_revision_and_events_bytes_unchanged(setup):
    before = events_bytes(setup.config)
    document = override_document()
    with TestClient(create_app(setup.config)) as client:
        assert (
            client.get("/referee/games/g_test/timeline", headers=AUTH).json()["rev"]
            == 1
        )
        saved = client.put(
            "/referee/games/g_test/overrides", json=document, headers=AUTH
        )
        assert saved.status_code == 200 and saved.json() == {"rev": 2}
        assert (
            client.get("/referee/games/g_test/timeline", headers=AUTH).json()["rev"]
            == 2
        )
        assert (
            client.put(
                "/referee/games/g_test/overrides", json=document, headers=AUTH
            ).status_code
            == 409
        )
        assert client.put(
            "/referee/games/g_test/overrides", json=override_document(2), headers=AUTH
        ).json() == {"rev": 3}
    path = setup.config.local.overrides / "g_test.json"
    assert json.loads(path.read_bytes()) == override_document(2)
    assert events_bytes(setup.config) == before
    assert not list(path.parent.glob("*.tmp"))


@pytest.mark.parametrize(
    "document",
    [
        {"base_rev": 1, "edits": [], "token": TOKEN},
        {"base_rev": True, "edits": []},
        {"base_rev": 0, "edits": []},
        {"base_rev": 1, "edits": [{"op": "unknown", "event_seq": 2}]},
        {
            "base_rev": 1,
            "edits": [{"op": "set_camera", "event_seq": 99, "preset": "top"}],
        },
        {"base_rev": 1, "edits": [{"op": "slowmo", "event_seq": 2, "rate": 0}]},
        {
            "base_rev": 1,
            "edits": [
                {"op": "set_taunt", "event_seq": 2, "text": "ok", "secret": TOKEN}
            ],
        },
    ],
)
def test_overrides_invalid_schema_and_event_reference(setup, document):
    with TestClient(create_app(setup.config)) as client:
        response = client.put(
            "/referee/games/g_test/overrides", json=document, headers=AUTH
        )
    assert response.status_code == 422
    assert TOKEN not in response.text
    assert not (setup.config.local.overrides / "g_test.json").exists()


def test_missing_injected_services_and_provider_failure_are_not_fake_success(setup):
    resources = replace(setup.config.referee, control=None, timeline=None)
    config = replace(setup.config, referee=resources)
    with TestClient(create_app(config)) as client:
        assert (
            client.post("/referee/games/g_test/suspend", headers=AUTH).status_code
            == 503
        )
        assert (
            client.get("/referee/games/g_test/timeline", headers=AUTH).status_code
            == 503
        )
    setup.timeline.failure = 404
    with TestClient(create_app(setup.config)) as client:
        response = client.put(
            "/referee/games/g_test/overrides", json=override_document(), headers=AUTH
        )
    assert response.status_code == 404
    assert not (setup.config.local.overrides / "g_test.json").exists()


def test_media_only_whitelisted_hash_and_loopback(setup):
    path = f"/media/audio/{AUDIO_KEY}.wav"
    with TestClient(create_app(setup.config)) as client:
        response = client.get(path)
        assert response.status_code == 200 and response.content.startswith(b"RIFF")
        assert (
            client.get(path, headers={"Authorization": f"Bearer {PLAYER}"}).status_code
            == 200
        )
        assert client.get("/referee/tracks").status_code == 401
        assert client.get(f"/media/audio/{'b' * 64}.wav").status_code == 404
    with TestClient(create_app(setup.config), client=("192.0.2.1", 5555)) as client:
        assert (
            client.get(
                path, headers={**AUTH, "X-Forwarded-For": "127.0.0.1"}
            ).status_code
            == 403
        )


@pytest.mark.parametrize(
    "key",
    [
        "..",
        "ab12",
        "A" * 64,
        "a" * 63,
        "a" * 65,
        "%2e%2e%2fsecret",
        "%2fetc%2fpasswd",
        "a%00",
    ],
)
def test_media_rejects_traversal_invalid_hash(setup, key):
    with TestClient(create_app(setup.config)) as client:
        assert client.get(f"/media/audio/{key}.wav").status_code == 404


def test_media_and_override_symlinks_cannot_escape(setup, tmp_path):
    secret = tmp_path / "outside"
    secret.write_bytes(b"private")
    audio = setup.config.local.audio / f"{AUDIO_KEY}.wav"
    audio.unlink()
    audio.symlink_to(secret)
    override = setup.config.local.overrides / "g_test.json"
    override.symlink_to(secret)
    with TestClient(create_app(setup.config)) as client:
        assert client.get(f"/media/audio/{AUDIO_KEY}.wav").status_code == 404
        assert (
            client.put(
                "/referee/games/g_test/overrides",
                json=override_document(),
                headers=AUTH,
            ).status_code
            == 503
        )
    assert secret.read_bytes() == b"private"


def test_corrupt_database_and_override_resources_are_static_errors(setup):
    (setup.config.local.overrides / "g_test.json").write_text("bad-json")
    with TestClient(create_app(setup.config)) as client:
        assert (
            client.get("/referee/games/g_test/timeline", headers=AUTH).status_code
            == 503
        )
        with sqlite3.connect(setup.config.referee.database) as connection:
            connection.execute("DROP TABLE games")
        response = client.get("/referee/games/g_test", headers=AUTH)
    assert response.status_code == 503
    assert str(setup.config.referee.database) not in response.text


async def player_tool():
    return {"public": True}


async def mcp_tool(request):
    del request
    return JSONResponse({"mounted": True})


def test_factory_injects_t22_router_and_mcp_without_importing_t22(setup):
    router = APIRouter()
    router.add_api_route("/player/tools", player_tool)
    mcp = Starlette(routes=[Route("/", mcp_tool)])
    app = create_app(setup.config, AppExtensions(router, mcp))
    with TestClient(app) as client:
        assert client.get("/player/tools").json() == {"public": True}
        assert client.get("/mcp/").json() == {"mounted": True}
        assert (
            client.get(
                "/referee/tracks", headers={"Authorization": f"Bearer {PLAYER}"}
            ).status_code
            == 401
        )


def test_empty_token_fails_closed():
    with pytest.raises(ValueError, match="nonempty"):
        RefereeAuth("")
