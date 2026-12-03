"""Item96 native tools, both stages, director mapping and persisted unknown money."""

import asyncio
import json
from decimal import Decimal

import pytest
from tests.agents.llm.gateway_support import KEY
from tests.server.arena_support import HEADERS, client
from tests.server.bootstrap.serve_support import REFEREE
from tests.server.providers.gateway_support import gateway_bundle
from tests.server.showmatch.showmatch_support import frozen_state, start

from pkddz.agents.performance import personas
from pkddz.server.budget.arena_budget import ArenaBudgetUpdate
from pkddz.server.budget.arena_cost import ArenaBudgetError, ArenaLedger
from pkddz.store import read_llm_calls

AUTH = {"Authorization": "Bearer " + REFEREE}


@pytest.mark.parametrize("landlord", [1, 2])
async def test_three_native_protocols_bid_play_and_physical_director(
    tmp_path, monkeypatch, landlord
):
    bundle, model, _deepseek = await gateway_bundle(
        tmp_path, monkeypatch, landlord=landlord
    )
    try:
        result = await start(bundle, players=("openai", "claude", "gemini"))
        game = await finish_gateway(bundle, result.game_id)
        state = frozen_state(game)
        assert state.landlord_physical_seat == landlord
        assert state.engine_to_physical[0] == landlord and game.status() == "finished"
        assert {provider.config.tool_profile for provider in model.providers} == {
            "bid-v1",
            "play-v1",
        }
        async with client(bundle) as http:
            response = await http.get(
                f"/referee/games/{game.game_id}/llm-calls", headers=AUTH
            )
            live = (await http.get(f"/api/showmatch/games/{game.game_id}/live")).json()
        assert response.status_code == 200
        check_director(response.json(), state.engine_to_physical)
        assert live["cost_usd"] is None and live["spent_usd"] is None
        assert set(live["configured_players"]) >= {"openai", "claude", "gemini"}
        assert KEY not in json.dumps(response.json())
        check_isolation(model, state.engine_to_physical)
    finally:
        await bundle.close()


async def finish_gateway(bundle, game_id):
    """Bound the complete offline game while allowing loaded CI disk fsync."""
    game = bundle.showmatch.session.games[game_id]
    await asyncio.wait_for(asyncio.shield(game.task), 60)
    if game.play_task is not None:
        await asyncio.wait_for(asyncio.shield(game.play_task), 60)
    return game


def check_director(page, mapping):
    """Keep actual tokens, unknown cost and explicit physical-seat projection."""
    calls = [row for row in page["items"] if row["kind"] == "call"]
    assert {row["phase"] for row in calls} == {"bid", "play"}
    assert all(row["cost_usd"] is None and row["input_tokens"] > 0 for row in calls)
    visible = [row for row in calls if row["request"]["tools"]]
    assert {row["phase"] for row in visible} == {"bid", "play"}
    assert all(None not in row["request"]["tools"] for row in visible)
    assert all(
        row["physical_seat"] == mapping[row["engine_seat"]]
        for row in calls
        if row["phase"] == "play"
    )


def check_isolation(model, mapping):
    """An opponent reason/hand/seed never enters a model's own native history."""
    for observation in model.observations:
        assert not {"hands", "seed", "reason", "referee"}.intersection(observation)
    for request, observation in zip(model.requests, model.observations, strict=True):
        check_own_history(request, observation, mapping)


def check_own_history(request, observation, mapping):
    """Physical personas rotate; private OS remains in its own seat session."""
    seat = observation["my_seat"]
    physical = seat
    if observation.get("seat_space") != "physical":
        physical = mapping[seat]
    text = json.dumps(json.loads(request.content), ensure_ascii=False)
    assert personas.PERSONAS[physical].name in text
    assert all(
        "OS-PRIVATE-ENGINE-" + str(other) not in text
        for other in set(range(3)) - {seat}
    )


async def test_classic_mixed_costs_enable_200_blocks_and_restart(tmp_path, monkeypatch):
    bundle, model, deepseek = await gateway_bundle(tmp_path, monkeypatch)
    model.session = None
    deepseek.session = None
    config = bundle.arena.config
    try:
        async with client(bundle) as http:
            response = await http.post(
                "/api/arena/games",
                headers=HEADERS,
                json={"players": ["deepseek", "claude", "gemini"], "seed": 60},
            )
            assert response.status_code == 201, response.text
            game_id = response.json()["active_game_id"]
            await bundle.arena.games[game_id].task
            calls = read_llm_calls(bundle.database.connection, game_id)
            assert calls and model.requests and deepseek.requests
            known, before = known_and_unknown(bundle, game_id, calls)
            await enable_and_check(http, bundle, before)
            await off_continue_on(http, bundle)
    finally:
        await bundle.close()
    check_restored(config, game_id, known, before)


def known_and_unknown(bundle, game_id, calls):
    """Known exact costs accumulate while the total remains explicitly unknown."""
    known = sum(
        Decimal(call.response["accounting"]["exact_cost_usd"])
        for call in calls
        if call.response["accounting"]["complete"]
    )
    ledger = bundle.arena.ledger
    assert known > 0 and ledger.committed == known
    assert ledger.spent is None and ledger.data.games[game_id].spent == known
    return known, dict(ledger.data.games[game_id].unpriced_attempts)


def check_restored(config, game_id, known, before):
    """Persistent on survives restart and ordinary reconciliation keeps evidence."""
    restored = ArenaLedger(config)
    try:
        assert restored.limit_enabled and restored.spending_blocked
        assert restored.spent is None and restored.committed == known
        assert restored.data.games[game_id].unpriced_attempts == before
        with pytest.raises(ArenaBudgetError, match="未定价"):
            restored.reconcile_conservative()
        restored.update_budget(ArenaBudgetUpdate(budget_limit_enabled=False))
        assert not restored.spending_blocked and restored.spent is None
        assert restored.data.games[game_id].unpriced_attempts == before
    finally:
        restored.close()


async def off_continue_on(http, bundle):
    """Explicit off permits another offline gateway game and keeps history."""
    response = await http.post(
        "/api/arena/budget", headers=HEADERS, json={"budget_limit_enabled": False}
    )
    assert response.status_code == 200 and not response.json()["budget_limit_enabled"]
    response = await http.post(
        "/api/arena/games",
        headers=HEADERS,
        json={"players": ["openai", "greedy_bot", "random_bot"], "seed": 60},
    )
    assert response.status_code == 201, response.text
    await bundle.arena.games[response.json()["active_game_id"]].task
    response = await http.post(
        "/api/arena/budget", headers=HEADERS, json={"budget_limit_enabled": True}
    )
    assert response.status_code == 200 and response.json()["spending_blocked"]


async def enable_and_check(http, bundle, evidence):
    """Budget-on succeeds persistently and rejects both model classes before send."""
    response = await http.post(
        "/api/arena/budget", headers=HEADERS, json={"budget_limit_enabled": True}
    )
    assert response.status_code == 200, response.text
    status = response.json()
    assert status["budget_limit_enabled"] and status["spending_blocked"]
    assert status["spent_usd"] is None and "未定价" in status["error"]
    for kind in ("deepseek", "openai"):
        rejected = await http.post(
            "/api/arena/games",
            headers=HEADERS,
            json={"players": [kind, "greedy_bot", "random_bot"]},
        )
        assert rejected.status_code in (409, 503)
    rejected = await http.post("/api/arena/reconcile", headers=HEADERS, json={})
    assert rejected.status_code == 503
    ledger = bundle.arena.ledger
    assert next(iter(ledger.data.games.values())).unpriced_attempts == evidence
