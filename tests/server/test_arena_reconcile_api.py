"""Arena 保守核销只通过同源显式写入口，在共享准入锁内排干当前局。"""

import asyncio
from decimal import Decimal

import pytest
from tests.server.arena_support import HEADERS, FakeDeepSeek, arena_bundle, client


async def test_reconcile_requires_stopped_game_and_preserves_all_spending(
    tmp_path, monkeypatch
):
    entered = asyncio.Event()

    async def pending(_request):
        entered.set()
        await asyncio.Event().wait()

    fake = FakeDeepSeek(gate=pending)
    bundle, _ = await arena_bundle(tmp_path, monkeypatch, fake=fake)
    try:
        async with client(bundle) as http:
            created = await http.post("/api/arena/games", json={"seed": 60})
            game = created.json()["active_game_id"]
            await asyncio.wait_for(entered.wait(), 2)
            ledger = bundle.arena.ledger
            before = ledger.path.read_bytes()
            assert (await http.post("/api/arena/reconcile", json={})).status_code == 409
            assert ledger.path.read_bytes() == before
            paused = await http.post(f"/api/arena/games/{game}/pause", json={})
            assert paused.json()["spending_blocked"] is True
            assert paused.json()["spent_usd"] is None
            before = ledger.path.read_bytes()
            assert (await http.post("/api/arena/reconcile", json={})).status_code == 409
            assert ledger.path.read_bytes() == before
            stopped = await http.post(f"/api/arena/games/{game}/stop", json={})
            assert stopped.status_code == 200
            await _check_reconciled(bundle, http, fake, game)
    finally:
        await bundle.close()


async def _check_reconciled(bundle, http, fake, game):
    ledger = bundle.arena.ledger
    committed = ledger.committed
    calls = len(fake.requests)
    events = tuple(bundle.database.connection.execute("SELECT * FROM events"))
    response = await http.post("/api/arena/reconcile", json={})
    assert response.status_code == 200
    status = response.json()
    assert status["spending_blocked"] is False and status["status"] == "stopped"
    assert Decimal(status["spent_usd"]) == committed == ledger.worst_case
    assert Decimal(status["reserved_usd"]) == 0
    assert Decimal(status["cost_usd"]) == committed
    assert Decimal(status["total_cap_usd"]) == Decimal("2.00")
    assert Decimal(status["game_cap_usd"]) == Decimal("0.50")
    assert len(fake.requests) == calls
    assert tuple(bundle.database.connection.execute("SELECT * FROM events")) == events
    before = ledger.path.read_bytes()
    assert (await http.post("/api/arena/reconcile", json={})).json() == status
    assert ledger.path.read_bytes() == before
    assert (
        await http.post(f"/api/arena/games/{game}/resume", json={})
    ).status_code == 409
    fake.gate = None
    created = await http.post("/api/arena/games", json={"seed": 61})
    assert created.status_code == 201
    assert created.json()["active_game_id"] != game


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://outside.invalid"},
        {"Origin": "null"},
        {"Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "same-site"},
        {"X-Arena-Request": "0"},
        {"Content-Type": "text/plain"},
        {"Host": "outside.invalid:8100"},
        {"Host": "127.0.0.1:9999"},
    ],
)
async def test_reconcile_csrf_never_changes_blocked_ledger(
    tmp_path, monkeypatch, headers
):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch)
    try:
        bundle.arena.ledger.uncertain()
        before = bundle.arena.ledger.path.read_bytes()
        async with client(bundle) as http:
            response = await http.post("/api/arena/reconcile", json={}, headers=headers)
        assert response.status_code == 403
        assert bundle.arena.ledger.path.read_bytes() == before
    finally:
        await bundle.close()


@pytest.mark.parametrize("peer", ["192.0.2.1", "outside.invalid"])
async def test_reconcile_requires_loopback_peer(tmp_path, monkeypatch, peer):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch)
    try:
        bundle.arena.ledger.uncertain()
        async with client(bundle, host=peer) as http:
            assert (await http.post("/api/arena/reconcile", json={})).status_code == 403
        assert bundle.arena.ledger.data.blocked
    finally:
        await bundle.close()


@pytest.mark.parametrize("body", ['{"reset":true}', "null", "[]", "", '{"a":1,"a":1}'])
async def test_reconcile_only_accepts_empty_json_object(tmp_path, monkeypatch, body):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch)
    try:
        bundle.arena.ledger.uncertain()
        async with client(bundle) as http:
            response = await http.post(
                "/api/arena/reconcile",
                content=body,
                headers={**HEADERS, "Content-Type": "application/json"},
            )
        assert response.status_code == 422 and bundle.arena.ledger.data.blocked
    finally:
        await bundle.close()


async def test_reconcile_missing_header_and_get_never_unlock(tmp_path, monkeypatch):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch)
    try:
        bundle.arena.ledger.uncertain()
        async with client(bundle) as http:
            http.headers.clear()
            assert (await http.post("/api/arena/reconcile", json={})).status_code == 403
            assert (await http.get("/api/arena/reconcile")).status_code == 405
            status = (await http.get("/api/arena/status")).json()
            assert status["spending_blocked"] is True and status["spent_usd"] is None
    finally:
        await bundle.close()


async def test_reconcile_obeys_shared_admission_and_shutdown(tmp_path, monkeypatch):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch)
    try:
        bundle.arena.ledger.uncertain()
        bundle.arena.admission.claim("other-entry", lambda: "paused")
        async with client(bundle) as http:
            assert (await http.post("/api/arena/reconcile", json={})).status_code == 409
            assert bundle.arena.ledger.data.blocked
            bundle.arena.admission.release("other-entry")
            bundle.arena.admission.closing = True
            assert (await http.post("/api/arena/reconcile", json={})).status_code == 503
            assert bundle.arena.ledger.data.blocked
            bundle.arena.admission.closing = False
    finally:
        await bundle.close()


async def test_reconcile_refuses_orphan_inflight_task_even_without_slot(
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
            created = await http.post("/api/arena/games", json={"seed": 60})
            game = created.json()["active_game_id"]
            await asyncio.wait_for(entered.wait(), 2)
            bundle.arena.admission.release(game)
            before = bundle.arena.ledger.path.read_bytes()
            assert (await http.post("/api/arena/reconcile", json={})).status_code == 409
            assert bundle.arena.ledger.path.read_bytes() == before
    finally:
        await bundle.close()
