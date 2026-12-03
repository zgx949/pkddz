"""B1 实际 T22 HTTP/MCP/进程内共享16/2/10账户和同Task锁。"""

import asyncio

import httpx2
import pytest
from mcp.shared.exceptions import MCPError
from tests.server.http.player_support import clients, loopback, mcp_client
from tests.server.runtime.runtime_support import RuntimeHarness

from pkddz.agents import ToolInvocation
from pkddz.engine import CallKind, CallOutcome, Seat


@pytest.fixture
async def instance(tmp_path):
    runtime = RuntimeHarness(tmp_path, extra_game=True)
    yield runtime
    await runtime.close()


async def test_tcp_http_mcp_and_process_share_the_same_query_account(instance):
    game = instance.registry.game("game")
    budget = game.tools.turn_budget()
    async with (
        loopback(instance) as url,
        httpx2.AsyncClient(
            base_url=url, headers=instance.auth(), trust_env=False
        ) as client,
        mcp_client(client, f"{url}/mcp") as mcp,
    ):
        for _ in range(5):
            response = await client.post("/player/tools/get_rules", json={})
            assert response.status_code == 200
            result = await mcp.call_tool("get_rules", {})
            assert not result.is_error
        assert budget.snapshot().queries_left == 6
        await process_query(game, "internal")
        assert budget.snapshot().queries_left == 5
        assert game.tools.turn_budget() is budget
        for _ in range(5):
            assert (
                await client.post("/player/tools/get_rules", json={})
            ).status_code == 200
        assert budget.snapshot().queries_left == 0
        with pytest.raises(MCPError, match="Resource unavailable"):
            await mcp.call_tool("get_rules", {})
        assert budget.snapshot().queries_left == 0
    assert (
        instance.registry.game("other").tools.turn_budget().snapshot().queries_left
        == 16
    )


async def process_query(game, call_id):
    boundary = game.boundary()
    # 与 BaseAgent ToolExecution 相同的公开作用域/预算/桥；不创建驱动 Task。
    async with boundary.execution_scope():
        budget = game.tools.turn_budget()
        budget.reserve(call_id, CallKind.QUERY)
        await boundary.dispatch(tool_invocation())
        budget.commit(
            call_id, CallOutcome.SUCCESS, reason="deterministic internal query"
        )


def tool_invocation():
    return ToolInvocation("internal", "get_rules", {})


async def test_two_submissions_shared_across_http_mcp_and_owner_replay(instance):
    game = instance.registry.game("game")
    account = game.tools.turn_budget()
    async with (
        loopback(instance) as url,
        httpx2.AsyncClient(
            base_url=url, headers=instance.auth(), trust_env=False
        ) as client,
        mcp_client(client, f"{url}/mcp") as mcp,
    ):
        first = {"turn_id": 1, "request_id": "first", "cards": "?"}
        failed = (await client.post("/player/tools/submit_action", json=first)).json()
        assert failed["attempts_left"] == 1
        assert account.snapshot().submits_left == 1
        replay = await mcp.call_tool("submit_action", first)
        assert replay.structured_content == {**failed, "duplicate": True}
        assert account.snapshot().submits_left == 1
        await mcp.call_tool("submit_action", {**first, "request_id": "second"})
        assert account.snapshot().submits_left == 0
        assert game.engine.state.result.payload.cause == "illegal_twice"


async def test_off_turn_ten_is_shared_by_all_entrypoints(instance):
    game = instance.registry.game("game")
    session = game.sessions[Seat.FARMER_ONE]
    off_turn = game.tools.off_turn_queries(session)
    on_turn = game.tools.turn_budget().snapshot()
    async with (
        loopback(instance) as url,
        httpx2.AsyncClient(
            base_url=url, headers=instance.auth(1), trust_env=False
        ) as client,
        mcp_client(client, f"{url}/mcp") as mcp,
    ):
        for _ in range(3):
            assert (
                await client.post("/player/tools/get_rules", json={})
            ).status_code == 200
            assert not (await mcp.call_tool("get_rules", {})).is_error
        for _ in range(4):
            await session.dispatch("get_rules", {})
        assert off_turn.remaining() == 0
        assert game.tools.turn_budget().snapshot() == on_turn
        assert (
            await client.post("/player/tools/get_rules", json={})
        ).status_code == 503
        with pytest.raises(MCPError, match="Resource unavailable"):
            await mcp.call_tool("get_rules", {})
        assert game.tools.off_turn_queries(session) is off_turn


async def test_http_waits_on_same_process_lock_and_suspension_returns_409(instance):
    game = instance.registry.game("game")
    async with clients(instance) as client:
        started = asyncio.Event()

        async def request():
            started.set()
            return await client.post("/player/tools/get_rules", json={})

        async with game.tools.acquire_lock():
            task = asyncio.create_task(request())
            await started.wait()
            assert not task.done()
            assert game.tools.turn_budget().snapshot().queries_left == 16
        assert (await asyncio.wait_for(task, 1)).status_code == 200
        await instance.registry.suspend_manual("game")
        assert (
            await client.post("/player/tools/get_rules", json={})
        ).status_code == 409
        await instance.registry.resume_manual("game")
        assert (
            await client.post("/player/tools/get_rules", json={})
        ).status_code == 200
