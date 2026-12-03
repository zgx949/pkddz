"""T22 官方 SDK 客户端验证 Streamable HTTP 与真实玩家工具运行时。"""

import asyncio
import json

import httpx2
import pytest
from mcp import MCPError
from tests.server.http.player_support import (
    PlayerHarness,
    clients,
    loopback,
    mcp_client,
)

from pkddz.agents import TOOL_DEFINITIONS
from pkddz.engine import Seat, ToolCalled, fold
from pkddz.store import read_action_request


@pytest.fixture
def player(tmp_path):
    instance = PlayerHarness(tmp_path)
    yield instance
    instance.close()


def _result(result):
    assert not result.is_error
    assert json.loads(result.content[0].text) == result.structured_content
    return result.structured_content


async def _all_tools(player, client, session):
    listing = await session.list_tools()
    assert [tool.name for tool in listing.tools] == [d.name for d in TOOL_DEFINITIONS]
    schemas = (await client.get("/player/tools")).json()["tools"]
    assert schemas == [
        tool.model_dump(mode="json", by_alias=True, exclude_none=True)
        for tool in listing.tools
    ]
    rules = _result(await session.call_tool("get_rules", {}))
    assert rules["rules_config"]
    observation = _result(await session.call_tool("get_observation", {}))
    assert observation["my_seat"] == 0
    assert observation["my_hand"] == player.table.sessions[0].observation().my_hand
    legal = _result(await session.call_tool("list_legal_actions", {"kind": "single"}))
    assert legal["total"] == len(legal["actions"]) == legal["kinds_summary"]["single"]
    counter = _result(await session.call_tool("get_card_counter", {}))
    assert sum(counter["unseen_by_me"].values()) == 34
    submitted = _result(
        await session.call_tool(
            "submit_action",
            {
                "turn_id": observation["turn_id"],
                "request_id": "mcp-first",
                "cards": "3",
            },
        )
    )
    assert submitted["ok"]
    assert fold(player.table.engine.state.events) == player.table.engine.state


async def test_official_initialize_list_and_all_five_over_real_loopback(player):
    async with (
        loopback(player) as url,
        httpx2.AsyncClient(
            base_url=url, headers=player.auth(), trust_env=False
        ) as client,
        mcp_client(client, f"{url}/mcp") as session,
    ):
        await _all_tools(player, client, session)
        assert client.cookies == {}
    assert not player.table.tools.lock.locked()
    assert player.access.authenticate(player.auth()["Authorization"]).tools is (
        player.table.tools
    )


async def test_sdk_schema_failure_reaches_t17_before_invalid_params(player):
    async with clients(player) as client, mcp_client(client) as session:
        before = len(player.table.engine.state.events)
        with pytest.raises(MCPError) as error:
            await session.call_tool("get_observation", {"seat": 2})
        assert error.value.code == -32602
        assert player.table.tools.turn_budget().snapshot().queries_left == 15
        events = player.table.engine.state.events[before:]
        assert len(events) == 1 and isinstance(events[0], ToolCalled)
        assert events[0].payload.ok is False
        with pytest.raises(MCPError) as submit_error:
            await session.call_tool(
                "submit_action",
                {"turn_id": 1, "request_id": "invalid", "cards": "3", "emotion": "bad"},
            )
        assert submit_error.value.code == -32602
        assert player.table.tools.turn_budget().snapshot().submits_left == 1
        assert read_action_request(player.table.connection, "game", "invalid") is None


async def test_http_mcp_and_process_concurrently_share_single_budget(player):
    async with clients(player) as client, mcp_client(client) as session:
        results = await asyncio.gather(
            client.post("/player/tools/get_rules", json={}),
            session.call_tool("get_observation", {}),
            player.table.sessions[0].dispatch("get_card_counter", {}),
        )
        assert results[0].status_code == 200
        assert _result(results[1])["my_seat"] == 0
        assert results[2]["played"]
        assert player.table.tools.turn_budget().snapshot().queries_left == 13
        assert len(player.table.engine.state.events) == 6
        assert len({id(player.runtime("game", seat).tools) for seat in Seat}) == 1


async def test_mixed_submit_owner_replay_preserves_cache_events_and_balance(player):
    args = {"turn_id": 1, "request_id": "one-owner", "cards": "?"}
    async with clients(player) as client, mcp_client(client) as session:
        first, other, internal = await asyncio.gather(
            client.post("/player/tools/submit_action", json=args),
            session.call_tool("submit_action", args),
            player.table.sessions[0].dispatch("submit_action", args),
        )
        values = [first.json(), _result(other), internal]
        assert sum(bool(value.get("duplicate")) for value in values) == 2
        assert {value["reason_code"] for value in values} == {"PARSE_ERROR"}
        assert player.table.tools.turn_budget().snapshot().submits_left == 1
        before = player.table.engine.state
        cached = read_action_request(player.table.connection, "game", "one-owner")
        replay = _result(
            await session.call_tool("submit_action", {**args, "turn_id": 0})
        )
        assert replay == {**cached, "duplicate": True}
        assert player.table.engine.state == before
        assert (
            read_action_request(player.table.connection, "game", "one-owner") == cached
        )


async def test_each_mcp_http_request_rechecks_expiry_and_ignores_session_identity(
    player,
):
    async with clients(player) as client, mcp_client(client) as session:
        await session.list_tools()
        client.headers["Mcp-Session-Id"] = "synthetic-other-seat-session"
        client.headers.update(player.auth(1))
        visible = _result(await session.call_tool("get_observation", {}))
        assert visible["my_seat"] == 1
        assert (
            player.table.tools.off_turn_queries(player.table.sessions[1]).remaining()
            == 9
        )
        client.headers["Authorization"] = "Bearer synthetic-forgery"
        response = await client.post(
            "/mcp", json={"jsonrpc": "2.0", "id": 9, "method": "tools/list"}
        )
        assert response.status_code == 401


async def test_sdk_lifecycle_does_not_close_shared_runtime_or_leave_lock(player):
    async with clients(player) as client:
        async with mcp_client(client) as session:
            await session.call_tool("get_rules", {})
        assert not player.table.tools.lock.locked()
        response = await client.post("/player/tools/get_rules", json={})
        assert response.status_code == 200
        assert player.table.tools.turn_budget().snapshot().queries_left == 14
    assert player.table.connection.execute("SELECT 1").fetchone()[0] == 1
