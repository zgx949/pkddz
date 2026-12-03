"""T22 官方 SDK 协议边界、持续鉴权、OffTurn10 与断连取消。"""

import asyncio
from dataclasses import replace
from datetime import timedelta

import pytest
from mcp import MCPError, types
from tests.server.http.player_support import PlayerHarness, clients, mcp_client

from pkddz.agents.mcp.mcp_access import PlayerAccess, token_hash
from pkddz.store.security import credentials


@pytest.fixture
def player(tmp_path):
    instance = PlayerHarness(tmp_path)
    yield instance
    instance.close()


@pytest.mark.parametrize("ending", ["expiry", "revocation"])
async def test_open_sdk_client_cannot_cache_old_authority(player, ending):
    async with clients(player) as client, mcp_client(client) as session:
        assert len((await session.list_tools()).tools) == 5
        if ending == "expiry":
            player.clock.now += timedelta(hours=1)
        else:
            credentials.delete_credential(
                player.table.connection, token_hash(player.tokens[0])
            )
        result = await client.get("/mcp", headers={"Mcp-Session-Id": "old-identity"})
        assert result.status_code == 401
        assert player.table.tools.turn_budget().snapshot().queries_left == 16


@pytest.mark.parametrize(
    "changes,status",
    [
        ({"Origin": "https://evil.invalid"}, 403),
        ({"Host": "evil.invalid"}, 421),
    ],
)
async def test_sdk_preserves_origin_and_host_protection(player, changes, status):
    async with clients(player) as client:
        response = await client.post(
            "/mcp",
            headers=changes,
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert response.status_code == status


async def test_exact_mcp_route_never_redirects_or_mounts_mcp_twice(player):
    async with clients(player) as client:
        observed = []

        async def record(response):
            observed.append((response.request.url.path, response.status_code))

        client.event_hooks["response"].append(record)
        async with mcp_client(client) as session:
            await session.list_tools()
        assert observed and {path for path, _ in observed} == {"/mcp"}
        assert {status for _, status in observed} <= {200, 202}
        bad = await client.get("/mcp/mcp")
        assert bad.status_code == 404
        slash = await client.post(
            "/mcp/",
            json={"jsonrpc": "2.0", "id": 8, "method": "tools/list"},
            headers={"Accept": "application/json, text/event-stream"},
        )
        assert slash.status_code == 200


async def test_official_protocol_metadata_notifications_and_empty_batch(player):
    async with clients(player) as client, mcp_client(client) as session:
        await session.send_notification(types.InitializedNotification())
        result = await session.call_tool(
            "get_rules", {}, meta={"progressToken": "synthetic-progress"}
        )
        assert not result.is_error
        empty = await client.post(
            "/mcp",
            json=[],
            headers={"Accept": "application/json, text/event-stream"},
        )
        assert empty.status_code == 400
        assert player.table.tools.turn_budget().snapshot().queries_left == 15


async def test_off_turn_ten_queries_shared_across_http_mcp_and_process(player):
    async with clients(player) as client:
        client.headers.update(player.auth(1))
        async with mcp_client(client) as session:
            for _ in range(3):
                assert (
                    await client.post("/player/tools/get_rules", json={})
                ).status_code == 200
                await session.call_tool("get_observation", {})
                await player.table.sessions[1].dispatch("get_card_counter", {})
            assert (
                player.table.tools.off_turn_queries(
                    player.table.sessions[1]
                ).remaining()
                == 1
            )
            await session.call_tool("get_rules", {})
            denied = await client.post("/player/tools/get_rules", json={})
            assert denied.status_code != 200
            assert (
                player.table.tools.off_turn_queries(
                    player.table.sessions[1]
                ).remaining()
                == 0
            )
    assert player.table.tools.turn_budget().snapshot().queries_left == 16


async def test_mcp_internal_exception_is_safe_protocol_error(
    player, monkeypatch, caplog
):
    async def broken(*_args):
        raise OSError(f"synthetic db failure {player.tokens[0]}")

    monkeypatch.setattr(player.table.engine, "submit", broken)
    async with clients(player) as client, mcp_client(client) as session:
        with pytest.raises(MCPError) as error:
            await session.call_tool(
                "submit_action", {"turn_id": 1, "request_id": "broken", "cards": "3"}
            )
        assert error.value.code == -32603
        assert error.value.message == "Resource unavailable"
    assert player.tokens[0] not in caplog.text
    assert not player.table.tools.lock.locked()


async def test_disconnected_http_waiter_leaves_no_lock_or_new_tool_fact(player):
    reached = asyncio.Event()
    original = player.access.config.runtime

    def runtime(game_id, seat):
        reached.set()
        return original(game_id, seat)

    player.access = PlayerAccess(replace(player.access.config, runtime=runtime))
    player.mcp.access = player.access
    async with clients(player) as client:
        async with player.table.tools.acquire_lock():
            pending = asyncio.create_task(
                client.post("/player/tools/get_rules", json={})
            )
            await reached.wait()
            pending.cancel()
            with pytest.raises(asyncio.CancelledError):
                await pending
        assert len(player.table.engine.state.events) == 3
        response = await client.post("/player/tools/get_rules", json={})
        assert response.status_code == 200
        assert player.table.tools.turn_budget().snapshot().queries_left == 15
    assert not player.table.tools.lock.locked()
