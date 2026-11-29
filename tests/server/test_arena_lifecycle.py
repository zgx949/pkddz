import asyncio
import json

import httpx2
import pytest
from tests.server.arena_support import (
    BOT_PLAYERS,
    KEY,
    FakeDeepSeek,
    arena_bundle,
    client,
)

from pkddz.engine import GameStatus
from pkddz.server.referee_models import RefereeError
from pkddz.store import read_events, read_llm_calls


@pytest.mark.parametrize("status", [401, 402, 429, 500, 503])
async def test_http_failure_preserves_reservation_and_pauses_without_retry(
    tmp_path, monkeypatch, status
):
    async def failure(request):
        return httpx2.Response(
            status, request=request, json={"error": {"message": KEY}}
        )

    fake = FakeDeepSeek(gate=failure)
    bundle, _ = await arena_bundle(tmp_path, monkeypatch, fake=fake)
    try:
        async with client(bundle) as http:
            created = await http.post("/api/arena/games", json={})
            game_id = created.json()["active_game_id"]
            await asyncio.gather(
                bundle.arena.games[game_id].task, return_exceptions=True
            )
            state = (await http.get("/api/arena/status")).json()
            assert state["status"] == "paused" and state["cost_usd"] is None
            assert state["spent_usd"] is None and state["reserved_usd"] == "0.3024576"
            assert state["error"] and KEY not in json.dumps(state)
            assert len(fake.requests) == 1
            assert (
                await http.post(f"/api/arena/games/{game_id}/resume", json={})
            ).status_code == 409
            assert (
                await http.post(f"/api/arena/games/{game_id}/stop", json={})
            ).status_code == 200
            assert (await http.post("/api/arena/games", json={})).status_code == 503
            assert (
                await http.post("/api/arena/games", json={"players": BOT_PLAYERS})
            ).status_code == 201
            facts = read_events(bundle.database.connection, game_id)
            assert not any(event["type"] == "GameForfeited" for event in facts)
    finally:
        await bundle.close()


async def test_pause_inflight_retains_worst_case_and_keeps_same_seq_timeline(
    tmp_path, monkeypatch
):
    entered = asyncio.Event()

    async def block(_request):
        entered.set()
        await asyncio.Event().wait()

    fake = FakeDeepSeek(gate=block)
    bundle, speech = await arena_bundle(tmp_path, monkeypatch, fake=fake)
    try:
        async with client(bundle) as http:
            created = await http.post("/api/arena/games", json={})
            game_id = created.json()["active_game_id"]
            await entered.wait()
            live = (await http.get(f"/api/arena/games/{game_id}/live")).json()
            assert live["thinking_seat"] == 0 and live["calls"] == 1
            again = (await http.get(f"/api/arena/games/{game_id}/live")).json()
            assert again["timeline"] == live["timeline"] and again["seq"] == live["seq"]
            assert speech.calls == []
            paused = await http.post(f"/api/arena/games/{game_id}/pause", json={})
            assert paused.status_code == 200 and paused.json()["cost_usd"] is None
            assert len(fake.requests) == 1
            assert (
                bundle.registry.game(game_id).engine.state.status
                == GameStatus.SUSPENDED
            )
            calls = read_llm_calls(bundle.database.connection, game_id)
            assert len(calls) == 1 and "UNACCOUNTED_USAGE" in calls[0].error
    finally:
        await bundle.close()


async def test_budget_exhausted_before_any_http_is_honest_pause(tmp_path, monkeypatch):
    fake = FakeDeepSeek()
    bundle, _ = await arena_bundle(tmp_path, monkeypatch, fake=fake)
    try:
        async with client(bundle) as http:
            created = await http.post("/api/arena/games", json={"cost_cap_usd": "0.01"})
            game_id = created.json()["active_game_id"]
            await asyncio.gather(
                bundle.arena.games[game_id].task, return_exceptions=True
            )
            state = (await http.get("/api/arena/status")).json()
            assert state["status"] == "paused" and state["calls"] == 0
            assert state["cost_usd"] == "0" and state["error"]
            assert not fake.requests
    finally:
        await bundle.close()


async def test_controller_failure_retains_owned_resources_until_retry(
    tmp_path, monkeypatch
):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch, fake=FakeDeepSeek())
    controller_close = bundle.controller.close

    async def isolated():
        raise RefereeError(503, "Game control unavailable")

    monkeypatch.setattr(bundle.controller, "close", isolated)
    with pytest.raises(RefereeError):
        await bundle.close()
    assert not bundle.arena.ledger._closed
    assert not bundle.arena.providers.closed
    monkeypatch.setattr(bundle.controller, "close", controller_close)
    await bundle.close()
    assert bundle.arena.ledger._closed and bundle.arena.providers.closed


async def test_sdk_http_closes_after_controller_and_database(tmp_path, monkeypatch):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch, fake=FakeDeepSeek())
    async with client(bundle) as http:
        response = await http.post("/api/arena/games", json={})
        await bundle.arena.games[response.json()["active_game_id"]].task
    providers = bundle.arena.providers.owned
    assert providers and not any(
        provider.http.client.is_closed for provider in providers
    )
    await bundle.close()
    assert all(provider.http.client.is_closed for provider in providers)
    assert bundle.app.is_drained and bundle.arena.ledger._closed


async def test_same_seq_updates_calls_and_cost_without_recompiling_timeline(
    tmp_path, monkeypatch
):
    first, second, release = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def thinking(request):
        if not first.is_set():
            first.set()
            await release.wait()
            return _text_response(request)
        second.set()
        await asyncio.Event().wait()
        raise AssertionError("synthetic pending request unexpectedly released")

    bundle, speech = await arena_bundle(
        tmp_path, monkeypatch, fake=FakeDeepSeek(gate=thinking)
    )
    try:
        async with client(bundle) as http:
            response = await http.post("/api/arena/games", json={})
            game_id = response.json()["active_game_id"]
            await first.wait()
            before = (await http.get(f"/api/arena/games/{game_id}/live")).json()
            release.set()
            await second.wait()
            after = (await http.get(f"/api/arena/games/{game_id}/live")).json()
            assert before["seq"] == after["seq"]
            assert before["timeline"] == after["timeline"] and speech.calls == []
            assert before["calls"] == 1 and after["calls"] == 2
            assert before["cost_usd"] != after["cost_usd"]
            assert before["thinking_seat"] == after["thinking_seat"] == 0
    finally:
        await bundle.close()


def _text_response(request):
    return httpx2.Response(
        200,
        request=request,
        json={
            "id": "fake-text",
            "object": "chat.completion",
            "created": 0,
            "model": "deepseek-flash",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": "继续考虑工具"},
                }
            ],
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 10,
                "total_tokens": 110,
                "prompt_cache_hit_tokens": 0,
                "prompt_cache_miss_tokens": 100,
            },
        },
    )


async def test_actual_controller_isolation_keeps_resources_and_blocks_new_game(
    tmp_path, monkeypatch
):
    entered, cancelled, release = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def stubborn(_request):
        entered.set()
        try:
            await release.wait()
        except asyncio.CancelledError:
            cancelled.set()
            await release.wait()
        return _text_response(_request)

    bundle, _ = await arena_bundle(
        tmp_path, monkeypatch, fake=FakeDeepSeek(gate=stubborn), wait_stop=not_joined
    )
    try:
        async with client(bundle) as http:
            response = await http.post("/api/arena/games", json={})
            game_id = response.json()["active_game_id"]
            await entered.wait()
            paused = await http.post(f"/api/arena/games/{game_id}/pause", json={})
            assert paused.status_code == 503
            await cancelled.wait()
            assert (
                await http.post("/api/arena/games", json={"players": BOT_PLAYERS})
            ).status_code == 409
            with pytest.raises(RefereeError):
                await bundle.close()
            assert not bundle.arena.providers.closed and not bundle.arena.ledger._closed
    finally:
        release.set()
        await asyncio.gather(bundle.arena.games[game_id].task, return_exceptions=True)
        await bundle.close()


async def not_joined(_task):
    return False
