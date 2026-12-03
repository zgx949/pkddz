"""在线共享预算的严格输入、活局生效和v1持久恢复。"""

import asyncio
from decimal import Decimal

import pytest
from tests.server.arena_support import FakeDeepSeek, arena_bundle, client
from tests.server.showmatch.showmatch_sdk_support import HTTPGate
from tests.server.showmatch.showmatch_support import BOTS, bundle_at, finish, start

from pkddz.server.budget.arena_cost import ArenaLedger

CAPS = {"game_cap_usd": "10.00", "total_cap_usd": "100.00"}


async def test_budget_updates_live_showmatch_and_next_game_and_survives_restart(
    tmp_path, monkeypatch
):
    bundle, _ = await bundle_at(tmp_path, monkeypatch)
    original = bundle.arena.config
    try:
        created = await start(bundle, players=BOTS)
        await finish(bundle, created.game_id)
        async with client(bundle) as http:
            result = await http.post("/api/arena/budget", json=CAPS)
            assert result.status_code == 200
            assert result.json()["game_cap_usd"] == "10.00"
            status = (await http.get("/api/arena/status")).json()
            assert status["total_cap_usd"] == "100.00"
            path = f"/api/showmatch/games/{created.game_id}/live"
            live = (await http.get(path)).json()
            assert live["game_cap_usd"] == "10.00"
            assert live["total_cap_usd"] == "100.00"
            another = await start(bundle, players=BOTS)
            assert bundle.arena.ledger.game(another.game_id)[3] == Decimal("10")
    finally:
        await bundle.close()
    restored = ArenaLedger(original)
    try:
        assert restored.config.game_cap_usd == Decimal("10")
        assert restored.config.total_cap_usd == Decimal("100")
        assert restored.data.version == 1
    finally:
        restored.close()


@pytest.mark.parametrize(
    "invalid",
    [
        {"game_cap_usd": "-1"},
        {"game_cap_usd": "0"},
        {"game_cap_usd": "NaN"},
        {"game_cap_usd": "Infinity"},
        {"game_cap_usd": "0.09"},
        {"game_cap_usd": "1000.01"},
        {"total_cap_usd": "10000.01"},
        {"total_cap_usd": "1"},
        {"game_cap_usd": True},
        {"game_cap_usd": 10},
        {"unexpected": "field"},
        {"total_cap_usd": "bad"},
    ],
)
async def test_budget_invalid_inputs_are_422_without_mutation(
    tmp_path, monkeypatch, invalid
):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch)
    try:
        before = bundle.arena.ledger.path.read_bytes()
        async with client(bundle) as http:
            result = await http.post("/api/arena/budget", json={**CAPS, **invalid})
            assert result.status_code == 422
        assert bundle.arena.ledger.path.read_bytes() == before
    finally:
        await bundle.close()


@pytest.mark.parametrize(
    "headers",
    [
        {"X-Arena-Request": "0"},
        {"Origin": "https://outside.invalid"},
        {"Sec-Fetch-Site": "cross-site"},
        {"Content-Type": "text/plain"},
    ],
)
async def test_budget_requires_same_origin_csrf(tmp_path, monkeypatch, headers):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch)
    try:
        before = bundle.arena.ledger.path.read_bytes()
        async with client(bundle) as http:
            response = await http.post("/api/arena/budget", json=CAPS, headers=headers)
            assert response.status_code == 403
        assert bundle.arena.ledger.path.read_bytes() == before
    finally:
        await bundle.close()


async def test_budget_never_lowers_below_committed_or_unlocks(tmp_path, monkeypatch):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch)
    try:
        ledger = bundle.arena.ledger
        ledger.create("held", Decimal("0.5"))
        ledger.reserve("held", "unknown")
        ledger.uncertain()
        async with client(bundle) as http:
            result = await http.post(
                "/api/arena/budget",
                json={
                    "game_cap_usd": "0.10",
                    "total_cap_usd": "0.10",
                },
            )
            assert result.status_code == 422
            result = await http.post("/api/arena/budget", json=CAPS)
            assert result.status_code == 200 and result.json()["spending_blocked"]
            assert ledger.reserved == ledger.worst_case
    finally:
        await bundle.close()


async def test_budget_changes_current_classic_game_while_http_is_inflight(
    tmp_path, monkeypatch
):
    entered = asyncio.Event()

    async def pending(_request):
        entered.set()
        await asyncio.Event().wait()

    bundle, _ = await arena_bundle(
        tmp_path, monkeypatch, fake=FakeDeepSeek(gate=pending)
    )
    try:
        async with client(bundle) as http:
            created = await http.post("/api/arena/games", json={})
            await asyncio.wait_for(entered.wait(), 2)
            game = created.json()["active_game_id"]
            result = await http.post("/api/arena/budget", json=CAPS)
            assert result.status_code == 200 and result.json()["status"] == "running"
            status = (await http.get("/api/arena/status")).json()
            assert (
                status["game_cap_usd"] == "10.00"
                and status["total_cap_usd"] == "100.00"
            )
            assert bundle.arena.ledger.game(game)[3] == Decimal("10")
            assert not bundle.arena.games[game].task.done()
    finally:
        await bundle.close()


async def test_budget_changes_showmatch_live_before_first_bid_response(
    tmp_path, monkeypatch
):
    bundle, model = await bundle_at(tmp_path, monkeypatch)
    model.before = gate = HTTPGate()
    try:
        created = await start(bundle)
        await asyncio.wait_for(gate.entered.wait(), 2)
        async with client(bundle) as http:
            assert (await http.post("/api/arena/budget", json=CAPS)).status_code == 200
            path = f"/api/showmatch/games/{created.game_id}/live"
            live = (await http.get(path)).json()
            assert live["status"] == "running"
            assert live["game_cap_usd"] == "10.00" and live["total_cap_usd"] == "100.00"
            assert not bundle.showmatch.session.games[created.game_id].task.done()
    finally:
        await bundle.close()
