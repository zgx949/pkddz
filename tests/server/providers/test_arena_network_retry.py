"""真实离线SDK的瞬时故障重试、逐次核销与新局准入闭环。"""

import asyncio
from decimal import Decimal

import httpx2
import pytest
from tests.server.arena_support import FakeDeepSeek, arena_bundle, client
from tests.server.showmatch.showmatch_sdk_support import HTTPGate
from tests.server.showmatch.showmatch_support import bundle_at, finish, start


class NetworkFault:
    """只在指定阶段注入有界连接重置，其他HTTP沿真实MockTransport执行。"""

    def __init__(self, stage, failures):
        """记录注入次数与阶段。"""
        self.stage, self.remaining, self.failed = stage, failures, 0

    async def __call__(self, request, observation):
        """抛出真实HTTP连接异常，SDK负责分类。"""
        stage = "play"
        if observation.get("seat_space") == "physical":
            stage = "bid"
        if stage == self.stage and self.remaining:
            self.remaining -= 1
            self.failed += 1
            raise httpx2.ConnectError("synthetic network reset", request=request)


@pytest.mark.parametrize("stage", ["bid", "play"])
async def test_first_network_failure_retries_and_finishes_without_global_lock(
    tmp_path, monkeypatch, stage
):
    bundle, model = await bundle_at(
        tmp_path,
        monkeypatch,
        changes={
            "game_cap_usd": "10",
            "total_cap_usd": "100",
        },
    )
    model.before = fault = NetworkFault(stage, 1)
    try:
        result = await start(bundle)
        game = await finish(bundle, result.game_id)
        await asyncio.sleep(0)
        assert game.status() == "finished" and fault.failed == 1
        ledger = bundle.arena.ledger
        assert ledger.reserved == 0 and not ledger.data.blocked
        assert sum(ledger.conservative(result.game_id).values()) == ledger.worst_case
        assert ledger.game(result.game_id)[0] == len(model.requests)
        await start(bundle)
        assert not ledger.data.blocked
    finally:
        await bundle.close()


@pytest.mark.parametrize("stage", ["bid", "play"])
async def test_three_network_failures_fallback_current_turn_then_real_model_recovers(
    tmp_path, monkeypatch, stage
):
    bundle, model = await bundle_at(
        tmp_path,
        monkeypatch,
        changes={
            "game_cap_usd": "10",
            "total_cap_usd": "100",
        },
    )
    model.before = fault = NetworkFault(stage, 3)
    try:
        created = await start(bundle)
        game = await finish(bundle, created.game_id)
        await asyncio.sleep(0)
        ledger = bundle.arena.ledger
        assert fault.failed == 3 and game.status() == "finished"
        assert ledger.reserved == 0 and ledger.spent is not None
        assert not ledger.data.blocked
        charged = sum(ledger.conservative(created.game_id).values())
        assert charged == 3 * ledger.worst_case
        another = await start(bundle)
        assert another.game_id != created.game_id
        assert not ledger.data.blocked
    finally:
        await bundle.close()


async def test_showmatch_stop_reconcile_reopen_preserves_conservative_spend(
    tmp_path, monkeypatch
):
    bundle, model = await bundle_at(tmp_path, monkeypatch)
    model.before = gate = HTTPGate()
    try:
        created = await start(bundle)
        await asyncio.wait_for(gate.entered.wait(), 2)
        ledger = bundle.arena.ledger
        ledger.uncertain()
        async with client(bundle) as http:
            path = f"/api/showmatch/games/{created.game_id}/stop"
            stopped = await http.post(path, json={})
            assert stopped.status_code == 200 and stopped.json()["status"] == "stopped"
            reconciled = await http.post("/api/arena/reconcile", json={})
            assert reconciled.status_code == 200
            assert reconciled.json()["spending_blocked"] is False
            assert Decimal(reconciled.json()["reserved_usd"]) == 0
        assert ledger.spent >= ledger.worst_case
        model.before = None
        await start(bundle)
        assert not ledger.data.blocked
    finally:
        await bundle.close()


@pytest.mark.parametrize("status", [429, 500, 503])
async def test_classic_platform_errors_retry_three_times_then_allow_new_game(
    tmp_path, monkeypatch, status
):
    async def failure(request):
        if len(fake.requests) == 3:
            fake.gate = None
        return httpx2.Response(status, request=request, json={"error": "synthetic"})

    fake = FakeDeepSeek(gate=failure)
    bundle, _ = await arena_bundle(
        tmp_path,
        monkeypatch,
        fake=fake,
        changes={
            "game_cap_usd": "10",
            "total_cap_usd": "100",
        },
    )
    try:
        async with client(bundle) as http:
            result = await http.post("/api/arena/games", json={})
            game = result.json()["active_game_id"]
            await bundle.arena.games[game].task
            state = (await http.get("/api/arena/status")).json()
            assert state["status"] == "finished" and not state["spending_blocked"]
            assert len(fake.requests) > 3 and Decimal(state["reserved_usd"]) == 0
            assert Decimal(state["spent_usd"]) >= 3 * bundle.arena.ledger.worst_case
            fake.gate = None
            assert (await http.post("/api/arena/games", json={})).status_code == 201
    finally:
        await bundle.close()
