"""严格在途请求的未知费用证据必须跨关闭/重新开启完整保留。"""

import asyncio
import json
from decimal import Decimal

import pytest
from tests.server.arena_support import client
from tests.server.budget.test_budget_limit import PRICE, request, switch
from tests.server.showmatch.showmatch_sdk_support import HTTPGate, response
from tests.server.showmatch.showmatch_support import bundle_at

from pkddz.agents import ProviderResponse
from pkddz.server.arena.arena_config import ArenaConfig
from pkddz.server.budget.arena_cost import ArenaBudgetError, ArenaLedger
from pkddz.server.providers.arena_provider import BudgetedProvider


class UnknownGate:
    """严格预留之后暂停单次请求，再注入未知usage、异常或取消。"""

    def __init__(self, outcome):
        """绑定确定结果和真实异步门。"""
        self.outcome = outcome
        self.entered, self.release = asyncio.Event(), asyncio.Event()

    async def complete(self, _request):
        """网络门位于BudgetedProvider预留之后。"""
        self.entered.set()
        await self.release.wait()
        if self.outcome == "error":
            raise OSError("synthetic unaccounted request")
        return ProviderResponse()


async def finish_unknown(task, gate):
    if gate.outcome == "cancel":
        task.cancel()
    else:
        gate.release.set()
    result = (await asyncio.gather(task, return_exceptions=True))[0]
    if gate.outcome == "error":
        assert isinstance(result, OSError)
    elif gate.outcome == "cancel":
        assert isinstance(result, asyncio.CancelledError)
    else:
        assert isinstance(result, ProviderResponse) and result.usage is None


@pytest.mark.parametrize("outcome", ["usage", "error", "cancel"])
async def test_strict_uncertainty_persists_while_disabled(tmp_path, outcome):
    ledger = ArenaLedger(ArenaConfig(ledger_path=tmp_path / "ledger"))
    gate = UnknownGate(outcome)
    try:
        ledger.create("first", Decimal("0.5"))
        ledger.create("second", Decimal("0.5"))
        provider = BudgetedProvider(gate, ledger, "first", PRICE)
        task = asyncio.create_task(provider.complete(request("strict")))
        await asyncio.wait_for(gate.entered.wait(), 2)
        assert ledger.reserved == ledger.worst_case
        switch(ledger, enabled=False)
        await finish_unknown(task, gate)
        assert not ledger.spending_blocked and ledger.spent == 0
        assert ledger.data.blocked and json.loads(ledger.path.read_text())["blocked"]
        assert ledger.reserved == ledger.worst_case
        switch(ledger, enabled=True)
        assert ledger.spending_blocked and ledger.spent is None
        with pytest.raises(ArenaBudgetError):
            ledger.reserve("second", "denied")
        ledger.reconcile_conservative()
        assert not ledger.spending_blocked and ledger.reserved == 0
        assert ledger.spent == ledger.worst_case
        ledger.reserve("second", "allowed")
    finally:
        ledger.close()


async def missing_usage(request_value, _observation):
    return response(request_value, json.loads(request_value.content), None, usage=False)


async def set_limit(http, *, enabled):
    result = await http.post(
        "/api/arena/budget", json={"budget_limit_enabled": enabled}
    )
    assert result.status_code == 200
    return result.json()


async def create_paid(http, mode):
    result = await http.post(f"/api/{mode}/games", json={})
    assert result.status_code == 201
    if mode == "arena":
        return result.json()["active_game_id"]
    return result.json()["game_id"]


async def stop_game(http, mode, game_id):
    result = await http.post(f"/api/{mode}/games/{game_id}/stop", json={})
    assert result.status_code == 200


async def fail_strict_while_disabled(bundle, model, http, mode, outcome):
    gate = HTTPGate()
    model.before = gate
    if mode == "arena":
        model.session = None
    if outcome == "usage":
        model.script.append(missing_usage)
    game_id = await create_paid(http, mode)
    await asyncio.wait_for(gate.entered.wait(), 2)
    assert bundle.arena.ledger.reserved == bundle.arena.ledger.worst_case
    assert not (await set_limit(http, enabled=False))["spending_blocked"]
    if outcome == "usage":
        gate.release.set()
        task = bundle.arena.games.get(game_id)
        if task is not None:
            driver = task.task
        else:
            driver = bundle.showmatch.session.games[game_id].task
        await asyncio.wait_for(asyncio.gather(driver, return_exceptions=True), 5)
    await stop_game(http, mode, game_id)
    ledger = bundle.arena.ledger
    assert ledger.data.blocked and json.loads(ledger.path.read_text())["blocked"]
    status = (await http.get("/api/arena/status")).json()
    assert not status["spending_blocked"] and status["spent_usd"] == "0"


async def assert_paid_blocked(http, model):
    before = len(model.requests)
    for mode in ("arena", "showmatch"):
        rejected = await http.post(f"/api/{mode}/games", json={})
        assert rejected.status_code == 503
    assert len(model.requests) == before


@pytest.mark.parametrize("mode", ["arena", "showmatch"])
@pytest.mark.parametrize("outcome", ["usage", "cancel"])
async def test_reenable_rejects_both_paid_modes_until_reconciled(
    tmp_path, monkeypatch, mode, outcome
):
    bundle, model = await bundle_at(tmp_path, monkeypatch)
    try:
        async with client(bundle) as http:
            await fail_strict_while_disabled(bundle, model, http, mode, outcome)
            status = await set_limit(http, enabled=True)
            assert status["spending_blocked"] and status["spent_usd"] is None
            assert Decimal(status["reserved_usd"]) == bundle.arena.ledger.worst_case
            await assert_paid_blocked(http, model)
            settled = await http.post("/api/arena/reconcile", json={})
            assert settled.status_code == 200 and not settled.json()["spending_blocked"]
            assert (
                Decimal(settled.json()["spent_usd"]) == bundle.arena.ledger.worst_case
            )
            assert settled.json()["reserved_usd"] == "0"
            model.before = gate = HTTPGate()
            game_id = await create_paid(http, mode)
            await asyncio.wait_for(gate.entered.wait(), 2)
            assert bundle.arena.ledger.game(game_id)[0] == 1
            await stop_game(http, mode, game_id)
    finally:
        model.before.release.set()
        await bundle.close()
