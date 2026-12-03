"""经典模式审计失败不得借历史网络核销绕过全局核对。"""

import asyncio

import httpx2
import pytest
from tests.server.arena_support import FakeDeepSeek, arena_bundle, client

from pkddz.agents.audit import agent_logging


def fail_successful_audits(monkeypatch):
    original = agent_logging.append_llm_call

    def append(connection, call, **kwargs):
        if call.response["accounting"]["complete"]:
            raise OSError("synthetic audit persistence failure")
        return original(connection, call, **kwargs)

    monkeypatch.setattr(agent_logging, "append_llm_call", append)


@pytest.mark.parametrize("transient", [False, True])
async def test_audit_failure_blocks_paid_admission_even_after_network_settlement(
    tmp_path, monkeypatch, transient
):
    fake = FakeDeepSeek()

    async def network_failure(request):
        fake.gate = None
        raise httpx2.ConnectError("synthetic transient", request=request)

    if transient:
        fake.gate = network_failure
    fail_successful_audits(monkeypatch)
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
            created = await http.post("/api/arena/games", json={})
            game_id = created.json()["active_game_id"]
            game = bundle.arena.games[game_id]
            await asyncio.wait({game.task}, timeout=4)
            assert isinstance(game.task.exception(), OSError)
            status = (await http.get("/api/arena/status")).json()
            assert status["status"] != "stopped" and not game.stopped
            assert status["spending_blocked"] is True
            assert bool(bundle.arena.ledger.conservative(game_id)) == transient
            another = await http.post("/api/arena/games", json={})
            assert another.status_code in (409, 503)
            stopped = await http.post(f"/api/arena/games/{game_id}/stop", json={})
            assert stopped.status_code == 200
            assert (await http.post("/api/arena/games", json={})).status_code == 503
    finally:
        await bundle.close()
