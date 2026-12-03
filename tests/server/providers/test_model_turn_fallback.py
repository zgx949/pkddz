import asyncio
import json
from decimal import Decimal

import httpx2
import pytest
from tests.server.arena_support import FakeDeepSeek, arena_bundle, client
from tests.server.providers.gateway_support import NativeGateway, private_gateway
from tests.server.showmatch.showmatch_sdk_support import latest_observation
from tests.server.showmatch.showmatch_support import bundle_at, finish, start

from pkddz.agents import sdk
from pkddz.engine import GameStatus
from pkddz.store import read_llm_calls


def rejected(request):
    return httpx2.Response(
        400,
        request=request,
        json={
            "error": {
                "type": "invalid_request_error",
                "code": "content_filter",
                "message": "This turn was rejected by upstream policy.",
            }
        },
    )


async def test_classic_one_failed_turn_uses_greedy_then_calls_real_model(
    tmp_path, monkeypatch
):
    fake = FakeDeepSeek()
    original = fake.handle

    async def handle(request):
        result = await original(request)
        if len(fake.requests) == 1:
            return rejected(request)
        return result

    fake.handle = handle
    bundle, _speech = await arena_bundle(
        tmp_path,
        monkeypatch,
        fake=fake,
        changes={
            "game_cap_usd": "10",
            "total_cap_usd": "100",
        },
    )
    try:
        created = await bundle.arena.create(
            ("deepseek", "greedy_bot", "greedy_bot"), 60, Decimal("10")
        )
        game_id = created["active_game_id"]
        await asyncio.wait_for(bundle.arena.games[game_id].task, 20)
        state = bundle.registry.game(game_id).engine.state
        assert state.status == GameStatus.FINISHED and len(fake.requests) > 1
        calls = read_llm_calls(bundle.database.connection, game_id)
        errors = [call for call in calls if call.error]
        assert len(errors) == 1 and "HTTP 400" in errors[0].error
        assert "This turn was rejected" in errors[0].error
        assert any("本回合模型故障" in str(event) for event in state.events)
        assert not bundle.arena.ledger.spending_blocked
    finally:
        await bundle.close()


async def test_showmatch_bid_and_play_errors_fallback_and_audit_both_phases(
    tmp_path, monkeypatch
):
    bundle, model = await bundle_at(
        tmp_path,
        monkeypatch,
        changes={
            "game_cap_usd": "10",
            "total_cap_usd": "100",
        },
    )
    original = model.handle
    failed = set()

    async def handle(request):
        result = await original(request)
        observation = latest_observation(json.loads(request.content)["messages"])
        phase = observation.get("seat_space", "engine")
        if phase not in failed:
            failed.add(phase)
            return rejected(request)
        return result

    model.handle = handle
    try:
        result = await start(bundle)
        game = await finish(bundle, result.game_id)
        assert game.status() == "finished" and failed == {"physical", "engine"}
        records = game.owner.journal.records
        audits = [record for record in records if record.type == "BidCallAudited"]
        assert any("HTTP 400" in str(record) for record in audits)
        calls = read_llm_calls(bundle.database.connection, result.game_id)
        assert any("HTTP 400" in str(call.error) for call in calls)
        assert len(model.requests) > 6 and not bundle.arena.ledger.spending_blocked
        assert any(record.type == "BidActionAccepted" for record in records)
    finally:
        await bundle.close()


@pytest.mark.parametrize("kind", ["openai", "claude", "gemini"])
async def test_classic_all_gateway_models_use_real_pydantic_tools(
    tmp_path, monkeypatch, kind
):
    model = NativeGateway()
    credentials = private_gateway(tmp_path)
    monkeypatch.setattr(sdk, "create_gateway_provider", model.factory)
    bundle, _speech = await arena_bundle(
        tmp_path,
        monkeypatch,
        changes={
            "gateway": {"env_file": str(credentials)},
            "budget_limit_enabled": False,
        },
    )
    try:
        created = await bundle.arena.create(
            (kind, "greedy_bot", "greedy_bot"), 60, Decimal("0.50")
        )
        game_id = created["active_game_id"]
        await asyncio.wait_for(bundle.arena.games[game_id].task, 20)
        assert bundle.registry.game(game_id).engine.state.status == GameStatus.FINISHED
        assert model.requests and all(provider.attempts for provider in model.providers)
        calls = read_llm_calls(bundle.database.connection, game_id)
        assert not [call.error for call in calls if call.error]
        async with client(bundle) as http:
            rows = (
                await http.get(f"/api/arena/audit/games/{game_id}/llm-calls")
            ).json()
        assert rows
    finally:
        await bundle.close()
