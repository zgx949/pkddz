"""固定审计契约与任意凭据碰撞；内容递归发现和隐藏分支仍安全。"""

import json

import pytest
from tests.server.arena_support import FakeDeepSeek, arena_bundle, client
from tests.server.audit.test_agent_log_boundaries import wrapped
from tests.server.audit.test_agent_logs import log_call
from tests.server.providers.test_provider_settings_api import URL, update

from pkddz.server.audit.agent_log_view import call_entry, present, present_games
from pkddz.server.audit.arena_audit_models import AuditCalls, AuditGames
from pkddz.store import append_llm_call

AUDIT = "/api/arena/audit/games"
OPAQUE = "opaque-synthetic-audit-credential"
ENTRY = {
    "id",
    "seq",
    "phase",
    "kind",
    "turn_id",
    "seat",
    "agent_id",
    "model_id",
    "ts",
    "latency_ms",
    "input_tokens",
    "output_tokens",
    "cost_usd",
    "error",
    "request",
    "response",
}
OPTIONAL = {"physical_seat", "engine_seat", "decision_id"}
REQUEST = {"system", "prompt", "messages", "tools", "raw"}
RESPONSE = {"text", "tool_calls", "raw"}
ERROR = {"summary", "details"}
PAGE = {"items", "next_after_id", "has_more"}
GAME = {
    "game_id",
    "track_id",
    "status",
    "started_at",
    "finished_at",
    "call_count",
    "error_count",
    "models",
}
WORDS = sorted(
    ENTRY
    | OPTIONAL
    | REQUEST
    | RESPONSE
    | ERROR
    | PAGE
    | GAME
    | {"games", "name", "arguments", "bid", "play", "call", "FINISHED"}
)


def collision_call(marker):
    return log_call(
        error=json.dumps({"message": f"failure {marker} {OPAQUE}"})
    ).model_copy(
        update={
            "game_id": "game",
            "agent_id": OPAQUE,
            "request": {
                "model_id": f"model-{marker}",
                "headers": [["x-api-key", OPAQUE]],
                "messages": [{"role": "user", "content": f"prompt {marker} {OPAQUE}"}],
                "tools": [{"name": "submit_action"}],
            },
            "response": {
                "text": f"reply {marker} {OPAQUE}",
                "tool_calls": [
                    {
                        "name": "submit_action",
                        "arguments": {"reason": f"thought {marker} {OPAQUE}"},
                    }
                ],
            },
        }
    )


def assert_item(item, phase):
    assert ENTRY <= set(item) <= ENTRY | OPTIONAL
    assert item["phase"] == phase and item["kind"] == "call"
    assert set(item["request"]) == REQUEST
    assert set(item["response"]) == RESPONSE
    assert set(item["error"]) == ERROR
    assert isinstance(item["request"]["messages"], list)
    assert isinstance(item["request"]["tools"], list)
    assert_calls(item["response"]["tool_calls"])
    assert OPAQUE not in json.dumps(item)


def assert_calls(calls):
    assert isinstance(calls, list)
    assert all(set(call) == {"name", "arguments"} for call in calls)


@pytest.mark.parametrize("marker", WORDS)
@pytest.mark.parametrize("phase", ["bid", "play"])
@pytest.mark.parametrize("hidden", [False, True])
def test_all_fixed_call_keys_and_enums_survive_content_redaction(marker, phase, hidden):
    entry = call_entry(collision_call(marker), 1, 1, phase)
    entry.update(physical_seat=0, engine_seat=0, decision_id=1)
    if hidden:
        entry["response"] = wrapped({"token": OPAQUE}, 40)
    result = present(entry, (marker,))
    assert_item(result, phase)
    assert len(json.dumps(result)) < 262144
    if not hidden:
        assert marker not in result["model_id"]
        assert result["response"]["tool_calls"]
        assert "[REDACTED]" in result["response"]["text"]


@pytest.mark.parametrize("marker", WORDS)
def test_summary_contract_survives_collisions_and_discovers_embedded_credentials(
    marker,
):
    model = json.dumps({"token": OPAQUE, "text": OPAQUE})
    result = present_games(
        {
            "games": [
                {
                    "game_id": f"game-{marker}-{OPAQUE}",
                    "track_id": f"track-{marker}",
                    "status": "FINISHED",
                    "started_at": None,
                    "finished_at": None,
                    "call_count": 1,
                    "error_count": 0,
                    "models": [model, f"model-{marker}"],
                }
            ]
        },
        (marker,),
    )
    AuditGames.model_validate(result)
    assert set(result) == {"games"} and len(result["games"]) == 1
    row = result["games"][0]
    assert set(row) == GAME and row["status"] == "FINISHED"
    assert row["call_count"] == 1 and row["error_count"] == 0
    assert marker not in row["game_id"] and marker not in row["track_id"]
    assert OPAQUE not in json.dumps(result)


@pytest.mark.parametrize("marker", ["model_id", "request", "bid", "games"])
async def test_saved_credential_keeps_both_audit_endpoints_valid(
    tmp_path, monkeypatch, marker
):
    model = FakeDeepSeek()
    bundle, _ = await arena_bundle(tmp_path, monkeypatch, fake=model)
    try:
        append_llm_call(bundle.database.connection, collision_call(marker))
        async with client(bundle) as http:
            saved = await http.post(URL, json=update(api_key=marker))
            assert saved.status_code == 200
            summary = await http.get(AUDIT)
            page = await http.get(AUDIT + "/game/llm-calls")
            assert summary.status_code == page.status_code == 200
            assert_summary_page(summary.json(), marker)
            assert_call_page(page.json(), marker)
        assert model.requests == []
    finally:
        await bundle.close()


def assert_summary_page(document, marker):
    AuditGames.model_validate(document)
    assert set(document) == {"games"} and document["games"]
    assert all(set(row) == GAME for row in document["games"])
    assert all(marker not in model for model in document["games"][0]["models"])
    assert OPAQUE not in json.dumps(document)


def assert_call_page(document, marker):
    AuditCalls.model_validate(document)
    assert set(document) == PAGE and len(document["items"]) == 1
    item = document["items"][0]
    assert_item(item, "play")
    assert marker not in item["model_id"] and "[REDACTED]" in item["model_id"]
    assert document["next_after_id"] >= item["id"] and not document["has_more"]
