"""Item93 私有只读 Agent 对话：SQLite、过滤、游标、凭据与资源边界。"""

import json
from contextlib import closing

import pytest
from starlette.testclient import TestClient
from tests.server.director.referee_support import AUTH, SECRET, TOKEN, harness
from tests.store.store_fixtures import call

from pkddz.server.app import create_app
from pkddz.server.audit.agent_logs import PLAY_OFFSET
from pkddz.store import REDACTED, append_llm_call, open_database

URL = "/referee/games/g_test/llm-calls"


@pytest.fixture
def logs(tmp_path):
    setup = harness(tmp_path)
    with closing(open_database(setup.config.referee.database)) as connection:
        append_llm_call(connection, log_call())
        append_llm_call(connection, log_call(seat=1, error='{"message":"bad model"}'))
    return setup


def log_call(*, seat=0, error=None):
    return call(game_id="g_test").model_copy(
        update={
            "seat": seat,
            "error": error,
            "request": {
                "model_id": "offline",
                "messages": [
                    {"role": "system", "content": "local system"},
                    {"role": "user", "content": "local input"},
                ],
                "tools": [{"type": "function", "function": {"name": "submit_action"}}],
            },
            "response": {
                "text": "local output",
                "tool_calls": [
                    {
                        "function": {
                            "name": "submit_action",
                            "arguments": json.dumps(
                                {
                                    "move": "3333",
                                    "taunt": "hi",
                                    "reason": "r",
                                    "emotion": "smug",
                                }
                            ),
                        },
                    }
                ],
            },
        }
    )


def test_classic_inputs_outputs_tools_and_readonly(logs):
    database = logs.config.referee.database
    before = database.read_bytes()
    with TestClient(create_app(logs.config)) as client:
        response = client.get(URL, headers=AUTH)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    page = response.json()
    entry = page["items"][0]
    assert entry["phase"] == "play" and entry["seat"] == 0
    assert entry["seq"] == 1 and entry["id"] == PLAY_OFFSET + 1
    assert entry["model_id"] == "offline" and entry["latency_ms"] == 321
    assert entry["request"]["messages"][0]["role"] == "system"
    assert entry["request"]["tools"] == ["submit_action"]
    assert entry["response"]["tool_calls"][0]["arguments"]["move"] == "3333"
    assert entry["response"]["raw"]["text"] == "local output"
    assert page["next_after_id"] == PLAY_OFFSET + 2 and not page["has_more"]
    assert database.read_bytes() == before


@pytest.mark.parametrize(
    "query,seats",
    [
        ("seat=1", [1]),
        ("phase=bid", []),
        ("phase=play", [0, 1]),
        ("only_errors=true", [1]),
        ("seat=0&only_errors=true", []),
        (f"after_id={PLAY_OFFSET + 1}", [1]),
    ],
)
def test_filters_and_incremental_cursor(logs, query, seats):
    with TestClient(create_app(logs.config)) as client:
        response = client.get(URL + "?" + query, headers=AUTH)
    assert response.status_code == 200
    assert [entry["seat"] for entry in response.json()["items"]] == seats


@pytest.mark.parametrize(
    "query",
    [
        "seat=-1",
        "seat=3",
        "phase=other",
        "limit=0",
        "limit=501",
        "limit=1.2",
        "after_id=-1",
        "after_id=abc",
        "only_errors=bad",
        "seat=0&seat=1",
        "phase=bid&phase=play",
        "limit=1&limit=2",
        "after_id=0&after_id=1",
    ],
)
def test_invalid_queries_rejected_without_echo(logs, query):
    with TestClient(create_app(logs.config)) as client:
        response = client.get(URL + "?" + query, headers=AUTH)
    assert response.status_code == 422 and response.json() == {
        "detail": "Invalid request"
    }


@pytest.mark.parametrize(
    "game_id,status",
    [("missing", 404), ("..bad", 422), ("bad%00", 422), ("a" * 129, 422)],
)
def test_unknown_and_invalid_identity(logs, game_id, status):
    with TestClient(create_app(logs.config)) as client:
        response = client.get(f"/referee/games/{game_id}/llm-calls", headers=AUTH)
    assert response.status_code == status


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer player"},
        [("Authorization", f"Bearer {TOKEN}")] * 2,
    ],
)
def test_same_director_auth_no_anonymous_bypass(logs, headers):
    with TestClient(create_app(logs.config)) as client:
        assert client.get(URL, headers=headers).status_code == 401


def test_recursive_redaction_embedded_json_and_error(logs):
    credentials = [
        "opaque-apikey-123",
        "opaque-auth-456",
        "opaque-token-789",
        "opaque-secret-000",
    ]
    request = {
        "messages": [
            {"role": "user", "content": " ".join(credentials) + SECRET + TOKEN}
        ],
        "params": {"API_KEY": credentials[0], "Authorization": credentials[1]},
        "headers": [{"x-api-key": credentials[2]}],
        "encoded": json.dumps({"token": credentials[2], "secret": credentials[3]}),
    }
    value = log_call().model_copy(
        update={
            "request": request,
            "response": {
                "text": " ".join(credentials),
                "raw": {"token": credentials[2]},
            },
            "error": json.dumps(
                {"message": " ".join(credentials), "client_secret": credentials[3]}
            ),
        }
    )
    with closing(open_database(logs.config.referee.database)) as connection:
        append_llm_call(connection, value)
    with TestClient(create_app(logs.config)) as client:
        response = client.get(URL, headers=AUTH)
    assert response.status_code == 200
    assert all(
        credential not in response.text for credential in [*credentials, SECRET, TOKEN]
    )
    latest = response.json()["items"][-1]
    assert latest["request"]["raw"]["params"]["API_KEY"] == "[REDACTED]"
    assert latest["error"]["details"]["client_secret"] == REDACTED


def test_payload_protection_and_unknown_cost(logs):
    value = log_call().model_copy(
        update={
            "request": {"messages": [{"role": "user", "content": "a" * 200000}]},
            "response": {"accounting": {"complete": False}},
        }
    )
    with closing(open_database(logs.config.referee.database)) as connection:
        append_llm_call(connection, value)
    with TestClient(create_app(logs.config)) as client:
        response = client.get(URL, headers=AUTH)
    assert len(response.content) < 150000
    latest = response.json()["items"][-1]
    assert "已截断" in latest["request"]["messages"][0]["content"]
    assert latest["cost_usd"] is None and latest["input_tokens"] is None


def test_bounded_pages_no_skipped_calls(logs):
    with closing(open_database(logs.config.referee.database)) as connection:
        for _index in range(204):
            append_llm_call(connection, log_call())
    with TestClient(create_app(logs.config)) as client:
        first = client.get(URL, headers=AUTH).json()
        second = client.get(
            URL + f"?after_id={first['next_after_id']}", headers=AUTH
        ).json()
    assert len(first["items"]) == 200 and first["has_more"]
    assert len(second["items"]) == 6 and not second["has_more"]
    assert {row["id"] for row in first["items"]}.isdisjoint(
        row["id"] for row in second["items"]
    )
