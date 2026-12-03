"""预算总开关的真实SDK离线回归；不读取真实凭据或连接云端。"""

import asyncio
import json
from decimal import Decimal

import pytest
from tests.server.arena_support import FakeDeepSeek, arena_bundle, client

from pkddz.agents import ProviderRequest, ProviderResponse, TokenPrice, Usage
from pkddz.engine import GameStatus
from pkddz.server.arena.arena_config import ArenaConfig
from pkddz.server.budget.arena_budget import ArenaBudgetUpdate
from pkddz.server.budget.arena_cost import ArenaBudgetError, ArenaLedger
from pkddz.server.providers.arena_provider import BudgetedProvider

PRICE = TokenPrice(Decimal("0.30"), Decimal("1.20"), Decimal("0.30"))


def request(attempt):
    return ProviderRequest("logical", attempt, "fake", {}, (), ())


class Metered:
    """每次调用均验证未冻结；可注入未知usage和HTTP失败。"""

    def __init__(self, ledger, usage):
        """绑定当前测试的共享账本与确定响应。"""
        self.ledger, self.usage = ledger, usage

    async def complete(self, _request):
        """验证无冻结，再返回usage或注入异常。"""
        assert self.ledger.reserved == 0
        if isinstance(self.usage, BaseException):
            raise self.usage
        return ProviderResponse(usage=self.usage)

    async def aclose(self):
        """测试假提供方没有网络资源。"""
        pass


def switch(ledger, *, enabled):
    ledger.update_budget(ArenaBudgetUpdate(budget_limit_enabled=enabled))


async def invoke(provider, usage, attempt):
    if isinstance(usage, BaseException):
        with pytest.raises(OSError):
            await provider.complete(request(attempt))
        return
    await provider.complete(request(attempt))


@pytest.mark.parametrize("usage", [Usage(2_000_000, 4000), None, OSError("offline")])
async def test_unlimited_calls_have_no_reservation_or_global_block(tmp_path, usage):
    config = ArenaConfig(ledger_path=tmp_path / "ledger", budget_limit_enabled=False)
    ledger = ArenaLedger(config)
    try:
        ledger.create("new", Decimal("0.000001"))
        provider = BudgetedProvider(Metered(ledger, usage), ledger, "new", PRICE)
        for attempt in ("a", "b", "c", "d"):
            await invoke(provider, usage, attempt)
        calls, cost, reserved, _cap = ledger.game("new")
        assert calls == 4 and reserved == 0 and not ledger.data.blocked
        assert cost == 0 or cost > config.total_cap_usd
        switch(ledger, enabled=False)
    finally:
        ledger.close()
    restored = ArenaLedger(config.model_copy(update={"budget_limit_enabled": True}))
    try:
        assert not restored.limit_enabled and restored.game("new")[0] == 4
    finally:
        restored.close()


def test_disable_bypasses_committed_cap_and_enable_restores_protection(tmp_path):
    config = ArenaConfig(ledger_path=tmp_path / "ledger")
    ledger = ArenaLedger(config)
    try:
        ledger.create("old", Decimal("0.5"))
        ledger.reserve("old", "held")
        ledger.uncertain()
        ledger.update_budget(
            ArenaBudgetUpdate.model_validate(
                {
                    "budget_limit_enabled": False,
                    "game_cap_usd": "0.10",
                    "total_cap_usd": "0.10",
                }
            )
        )
        assert ledger.spent == 0 and not ledger.spending_blocked
        assert ledger.data.blocked and ledger.reserved > 0
        with pytest.raises(ValueError):
            switch(ledger, enabled=True)
        ledger.update_budget(
            ArenaBudgetUpdate.model_validate(
                {
                    "budget_limit_enabled": True,
                    "game_cap_usd": "0.5",
                    "total_cap_usd": "2",
                }
            )
        )
        assert ledger.spending_blocked and ledger.spent is None
        with pytest.raises(ArenaBudgetError):
            ledger.reserve("old", "denied")
        ledger.reconcile_conservative()
        assert not ledger.spending_blocked and ledger.spent > 0
    finally:
        ledger.close()


@pytest.mark.parametrize("initially_disabled", [False, True])
async def test_classic_paid_game_finishes_despite_historical_block(
    tmp_path, monkeypatch, initially_disabled
):
    bundle, _ = await arena_bundle(
        tmp_path,
        monkeypatch,
        fake=FakeDeepSeek(),
        changes={
            "budget_limit_enabled": not initially_disabled,
            "game_cap_usd": "0.000001",
            "total_cap_usd": "0.000001",
        },
    )
    try:
        ledger = bundle.arena.ledger
        ledger.data.blocked = True
        async with client(bundle) as http:
            response = await http.post(
                "/api/arena/budget",
                json={
                    "budget_limit_enabled": False,
                },
            )
            assert response.status_code == 200
            assert not response.json()["spending_blocked"]
            created = await http.post("/api/arena/games", json={})
            assert created.status_code == 201
            game_id = created.json()["active_game_id"]
            state = await asyncio.wait_for(bundle.arena.games[game_id].task, 20)
            assert state.status == GameStatus.FINISHED
            status = (await http.get("/api/arena/status")).json()
            assert (
                status["calls"] > 0
                and Decimal(status["spent_usd"]) > ledger.config.total_cap_usd
            )
            assert status["reserved_usd"] == "0"
            assert not status["budget_limit_enabled"] and not status["spending_blocked"]
    finally:
        await bundle.close()


def test_legacy_v1_missing_switch_uses_manifest(tmp_path):
    path = tmp_path / "ledger"
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "budget": {
                    "game_cap_usd": "1",
                    "total_cap_usd": "10",
                },
            }
        )
    )
    ledger = ArenaLedger(ArenaConfig(ledger_path=path, budget_limit_enabled=False))
    try:
        assert not ledger.limit_enabled and ledger.config.game_cap_usd == 1
    finally:
        ledger.close()


def test_enable_waits_for_unlimited_inflight_call(tmp_path):
    ledger = ArenaLedger(
        ArenaConfig(ledger_path=tmp_path / "ledger", budget_limit_enabled=False)
    )
    try:
        ledger.create("game", Decimal("0.5"))
        ledger.start_unlimited("game", "pending")
        with pytest.raises(ValueError, match="在途"):
            switch(ledger, enabled=True)
        assert not ledger.limit_enabled
        ledger.finish_unlimited("game", "pending", Decimal("0.01"))
        switch(ledger, enabled=True)
        assert ledger.limit_enabled and ledger.game("game")[:3] == (
            1,
            Decimal("0.01"),
            0,
        )
        with pytest.raises(ArenaBudgetError):
            ledger.reserve("game", "one")
            ledger.reserve("game", "two")
    finally:
        ledger.close()


async def test_disable_during_strict_inflight_settles_then_stops_reserving(
    tmp_path, monkeypatch
):
    entered, release = asyncio.Event(), asyncio.Event()
    fake = FakeDeepSeek()

    async def pending(request_value):
        entered.set()
        await release.wait()
        fake.gate = None
        return await fake.handle(request_value)

    fake.gate = pending
    bundle, _ = await arena_bundle(tmp_path, monkeypatch, fake=fake)
    try:
        async with client(bundle) as http:
            created = await http.post("/api/arena/games", json={})
            await asyncio.wait_for(entered.wait(), 2)
            assert bundle.arena.ledger.reserved > 0
            result = await http.post(
                "/api/arena/budget", json={"budget_limit_enabled": False}
            )
            assert result.status_code == 200
            release.set()
            game_id = created.json()["active_game_id"]
            await asyncio.wait_for(bundle.arena.games[game_id].task, 20)
            assert bundle.arena.status()["status"] == "finished"
            assert bundle.arena.ledger.reserved == 0
            assert bundle.arena.ledger.game(game_id)[0] > 1
    finally:
        release.set()
        await bundle.close()
