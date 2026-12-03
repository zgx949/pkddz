"""Item103 同源免令牌只读审计、全字段一致性和长对话降级。"""

import json

import pytest
from tests.server.arena_support import (
    BOT_PLAYERS,
    FakeDeepSeek,
    arena_bundle,
    client,
)
from tests.server.audit.test_agent_log_boundaries import http_entry, wrapped
from tests.server.audit.test_agent_logs import log_call
from tests.server.bootstrap.serve_support import REFEREE
from tests.server.showmatch.showmatch_support import bundle_at, finish, start

from pkddz.server.audit.arena_audit_games import _model
from pkddz.store import append_llm_call

AUDIT = "/api/arena/audit/games"
AUTH = {"Authorization": "Bearer " + REFEREE}


async def test_audit_matches_referee_exactly_and_never_writes(tmp_path, monkeypatch):
    bundle, model = await bundle_at(tmp_path, monkeypatch)
    try:
        created = await start(bundle)
        game = await finish(bundle, created.game_id)
        paths = [game.owner.path, bundle.database.path, bundle.arena.ledger.path]
        before = [path.read_bytes() for path in paths]
        request_count = len(model.requests)
        async with client(bundle) as http:
            url = f"{AUDIT}/{created.game_id}/llm-calls?limit=500"
            public = await http.get(url)
            referee = await http.get(
                f"/referee/games/{created.game_id}/llm-calls?limit=500", headers=AUTH
            )
            assert public.status_code == 200 and public.json() == referee.json()
            assert public.headers["cache-control"] == "no-store"
            games = (await http.get(AUDIT)).json()["games"]
            entry = next(row for row in games if row["game_id"] == created.game_id)
            calls = [item for item in public.json()["items"] if item["kind"] == "call"]
            assert entry["call_count"] == len(calls) and entry["error_count"] == 0
            assert entry["models"] == ["deepseek-flash"]
            assert entry["status"] == "FINISHED" and entry["finished_at"]
            assert (
                await http.get(f"/referee/games/{created.game_id}/llm-calls")
            ).status_code == 401
        assert len(model.requests) == request_count
        assert [path.read_bytes() for path in paths] == before
    finally:
        await bundle.close()


async def test_classic_list_counts_pagination_and_recursively_redacts(
    tmp_path, monkeypatch
):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch, fake=FakeDeepSeek())
    try:
        async with client(bundle) as http:
            created = (
                await http.post("/api/arena/games", json={"players": BOT_PLAYERS})
            ).json()
            game_id = created["active_game_id"]
            await bundle.arena.games[game_id].task
            append_reasoning(bundle, game_id)
            entry = (await http.get(f"{AUDIT}/{game_id}/llm-calls?limit=1")).json()
            text = json.dumps(entry)
            assert (
                "synthetic-audit-secret" not in text and "/private/service" not in text
            )
            assert_reasoning(text)
            assert not entry["has_more"] and entry["next_after_id"] > 0
            assert (
                await http.get(
                    f"{AUDIT}/{game_id}/llm-calls?after_id={entry['next_after_id']}"
                )
            ).json()["items"] == []
            rows = (await http.get(AUDIT + "?limit=1")).json()["games"]
            assert rows[0]["call_count"] >= 1 and rows[0]["models"] == ["offline"]
            assert (await http.get(AUDIT + "?limit=51")).status_code == 422
            assert (await http.get(AUDIT + "?limit=1&limit=2")).status_code == 422
    finally:
        await bundle.close()


def append_reasoning(bundle, game_id):
    raw = {
        "reasoning_content": "DeepSeek thinking",
        "thinking": "Claude thinking",
        "reasoning": "OpenAI reasoning",
        "tool_calls": [
            {"name": "submit_action", "arguments": {"reason": "inner thought"}}
        ],
        "headers": [["Authorization", "Bearer synthetic-audit-secret"]],
        "env_file": "/private/service/.env.production",
    }
    append_llm_call(
        bundle.database.connection,
        log_call().model_copy(
            update={
                "game_id": game_id,
                "response": raw,
                "request": {"model_id": "offline", "api_key": "synthetic-audit-secret"},
            }
        ),
    )


def assert_reasoning(text):
    assert all(
        word in text
        for word in (
            "DeepSeek thinking",
            "Claude thinking",
            "OpenAI reasoning",
            "inner thought",
        )
    )


@pytest.mark.parametrize("suffix", ["", "/missing/llm-calls"])
@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://evil.example"},
        {"Sec-Fetch-Site": "cross-site"},
        {"Referer": "http://127.0.0.1:8100.evil/"},
        {"X-Arena-Request": ""},
    ],
)
async def test_private_audit_rejects_cross_site_get(
    tmp_path, monkeypatch, suffix, headers
):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch)
    try:
        async with client(bundle) as http:
            assert (await http.get(AUDIT + suffix, headers=headers)).status_code == 403
    finally:
        await bundle.close()


def test_oversized_success_retains_model_usage_reasoning_response_and_no_error(
    tmp_path,
):
    messages = [
        {"role": "user", "content": "long safe conversation " * 300} for _ in range(75)
    ]
    response, entry = http_entry(
        tmp_path,
        request={"model_id": "deepseek-flash", "messages": messages},
        response={
            "text": "real successful response",
            "reasoning_content": "real reasoning",
            "tool_calls": [
                {
                    "name": "submit_action",
                    "arguments": {"reason": "my internal reasoning"},
                }
            ],
        },
        error=None,
    )
    assert entry["model_id"] == "deepseek-flash" and entry["error"] is None
    assert entry["input_tokens"] is not None and entry["latency_ms"] == 321
    assert (
        "real successful response" in response.text
        and "real reasoning" in response.text
    )
    assert "my internal reasoning" in response.text and "已截断" in response.text
    assert len(response.content) < 262144


def test_deep_unsafe_success_never_fabricates_error_or_leaks(tmp_path):
    response, entry = http_entry(
        tmp_path, response=wrapped({"token": "synthetic-deep-secret"}, 180), error=None
    )
    assert entry["error"] is None and "synthetic-deep-secret" not in response.text


def test_summary_model_name_redacts_before_clipping_long_opaque_key():
    marker = "opaque-" + "z" * 200
    assert _model(marker, (marker,)) == "[REDACTED]"
