"""Item103 真实 SDK、预算两分支、可信 IO 归责与可读中止原因。"""

import asyncio
from errno import ECONNRESET

import httpx2
import pytest
from tests.server.arena_support import FakeDeepSeek, arena_bundle, client
from tests.server.showmatch.showmatch_support import bundle_at, finish, start

from pkddz.store import read_llm_calls


@pytest.mark.parametrize("limited", [False, True])
@pytest.mark.parametrize(
    "fault", [ConnectionResetError, TimeoutError, httpx2.ReadError, 429, 503]
)
async def test_trusted_inner_io_retries_on_both_budget_paths(
    tmp_path, monkeypatch, limited, fault
):
    fake = FakeDeepSeek()

    async def fail_once(_request):
        fake.gate = None
        if isinstance(fault, int):
            return httpx2.Response(fault, json={"error": "synthetic"}, request=_request)
        raise fault("synthetic private transport details")

    fake.gate = fail_once
    bundle, _ = await arena_bundle(
        tmp_path,
        monkeypatch,
        fake=fake,
        changes={
            "budget_limit_enabled": limited,
            "game_cap_usd": "10",
            "total_cap_usd": "100",
        },
    )
    try:
        async with client(bundle) as http:
            created = (await http.post("/api/arena/games", json={})).json()
            game_id = created["active_game_id"]
            await bundle.arena.games[game_id].task
            rows = read_llm_calls(bundle.database.connection, game_id)
            assert rows[0].response["error"]["platform_failure"] in (
                "network",
                "429",
                "5xx",
            )
            assert len(fake.requests) > 1
            state = (await http.get("/api/arena/status")).json()
            assert state["status"] == "finished" and state["error"] is None
            assert not state["spending_blocked"]
    finally:
        await bundle.close()


@pytest.mark.parametrize("stage", ["bid", "play"])
async def test_unlimited_showmatch_audits_three_failures_and_recovers_next_turn(
    tmp_path, monkeypatch, stage
):
    bundle, model = await bundle_at(
        tmp_path, monkeypatch, changes={"budget_limit_enabled": False}
    )

    remaining = [3]

    async def fail(_request, observation):
        is_bid = observation.get("seat_space") == "physical"
        if is_bid == (stage == "bid") and remaining[0]:
            remaining[0] -= 1
            raise OSError(ECONNRESET, "synthetic opaque credential must not escape")

    model.before = fail
    try:
        created = await start(bundle)
        game = await finish(bundle, created.game_id)
        await asyncio.sleep(0)
        async with client(bundle) as http:
            live = await http.get(f"/api/showmatch/games/{created.game_id}/live")
            assert live.status_code == 200
            assert live.json()["error"] is None
            assert "opaque credential" not in live.text
        attempts = [
            item
            for item in model.observations
            if (item.get("seat_space") == "physical") == (stage == "bid")
        ]
        assert len(attempts) > 3 and game.status() == "finished"
        assert remaining == [0]
    finally:
        await bundle.close()


@pytest.mark.parametrize("status", [400, 401, 403, 422])
async def test_nontransient_status_is_not_retried_and_cannot_be_overwritten(
    tmp_path, monkeypatch, status
):
    async def refusal(request):
        return httpx2.Response(
            status,
            json={"error": "content_filter api_key=synthetic-secret-103"},
            request=request,
        )

    fake = FakeDeepSeek(gate=refusal)
    bundle, _ = await arena_bundle(
        tmp_path, monkeypatch, fake=fake, changes={"budget_limit_enabled": False}
    )
    try:
        async with client(bundle) as http:
            response = await http.post("/api/arena/games", json={})
            game_id = response.json()["active_game_id"]
            await bundle.arena.games[game_id].task
            state = await http.get("/api/arena/status")
            assert f"HTTP {status}" in state.json()["error"]
            assert "content_filter" in state.json()["error"]
            assert "synthetic-secret-103" not in state.text
            assert len(fake.requests) > 1
            assert state.json()["status"] == "finished"
    finally:
        await bundle.close()
