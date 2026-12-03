"""T22 玩家 HTTP 只经 T17 与 T24 真实工厂，无模型调用。"""

import asyncio

import pytest
from tests.server.http.player_support import PlayerHarness, clients

from pkddz.agents import TOOL_DEFINITIONS
from pkddz.engine import ToolCalled, fold
from pkddz.store import read_action_request


@pytest.fixture
def player(tmp_path):
    instance = PlayerHarness(tmp_path)
    yield instance
    instance.close()


async def test_player_schema_and_all_five_http_tools(player):
    async with clients(player) as client:
        listing = (await client.get("/player/tools")).json()["tools"]
        assert [tool["name"] for tool in listing] == [d.name for d in TOOL_DEFINITIONS]
        assert [tool["inputSchema"] for tool in listing] == [
            definition.parameters.model_json_schema() for definition in TOOL_DEFINITIONS
        ]
        for name in ("get_rules", "get_observation", "get_card_counter"):
            response = await client.post(f"/player/tools/{name}", json={})
            assert response.status_code == 200
        observation = response_for_observation(player)
        legal = await client.post(
            "/player/tools/list_legal_actions", json={"kind": "single", "page_size": 2}
        )
        assert legal.status_code == 200
        assert len(legal.json()["actions"]) == 2
        submitted = await client.post(
            "/player/tools/submit_action",
            json={"turn_id": observation.turn_id, "request_id": "first", "cards": "3"},
        )
        assert submitted.status_code == 200 and submitted.json()["ok"]


def response_for_observation(player):
    return player.table.sessions[0].observation()


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("get_rules", {"game_id": "another"}),
        ("get_observation", {"seat": 1}),
        ("list_legal_actions", {"page_size": 201}),
        ("get_card_counter", {"seat": 2}),
    ],
)
async def test_admitted_bad_query_is_counted_and_safely_recorded(
    player, tool, arguments
):
    async with clients(player) as client:
        response = await client.post(f"/player/tools/{tool}", json=arguments)
        assert response.status_code == 422
        assert response.json() == {"detail": "Invalid tool arguments"}
        assert player.table.tools.turn_budget().snapshot().queries_left == 15
        event = player.table.engine.state.events[-1]
        assert isinstance(event, ToolCalled) and not event.payload.ok
        assert fold(player.table.engine.state.events) == player.table.engine.state


async def test_preflight_rule_failure_and_duplicate_are_original_t17_results(player):
    async with clients(player) as client:
        args = {"turn_id": 1, "request_id": "owner", "cards": "?"}
        first = (await client.post("/player/tools/submit_action", json=args)).json()
        assert first["reason_code"] == "PARSE_ERROR" and first["attempts_left"] == 1
        before = player.table.engine.state
        cached = read_action_request(player.table.connection, "game", "owner")
        replay = await client.post("/player/tools/submit_action", json=args)
        assert replay.json() == {**first, "duplicate": True}
        wrong = await client.post(
            "/player/tools/submit_action", json=args, headers=player.auth(1)
        )
        assert wrong.json()["reason_code"] == "NOT_YOUR_TURN"
        assert "move" not in wrong.json() and "duplicate" not in wrong.json()
        stale = await client.post(
            "/player/tools/submit_action",
            json={**args, "request_id": "old", "turn_id": 0},
        )
        assert stale.json()["reason_code"] == "STALE_TURN"
        assert player.table.engine.state == before
        assert read_action_request(player.table.connection, "game", "owner") == cached
        assert player.table.tools.turn_budget().snapshot().submits_left == 1


async def test_pagination_and_counter_preserve_process_result_and_budget(player):
    async with clients(player) as client:
        first = (await client.post("/player/tools/list_legal_actions", json={})).json()
        page = await client.post(
            "/player/tools/list_legal_actions",
            json={"kind": "single", "page": 2, "page_size": 2},
        )
        all_singles = [a for a in first["actions"] if a["kind"] == "single"]
        assert page.json()["actions"] == all_singles[2:4]
        assert page.json()["total"] == len(all_singles)
        assert page.json()["kinds_summary"] == {"single": len(all_singles)}
        counter = (await client.post("/player/tools/get_card_counter", json={})).json()
        same = await player.table.sessions[0].dispatch("get_card_counter", {})
        assert counter == same
        assert player.table.tools.turn_budget().snapshot().queries_left == 12


async def test_failure_terminal_restores_after_real_reopen_without_second_charge(
    player,
):
    args = {"turn_id": 1, "request_id": "input-owner", "cards": "3", "emotion": "bad"}
    async with clients(player) as client:
        result = await client.post("/player/tools/submit_action", json=args)
        assert result.status_code == 422
    player.reopen()
    before = player.table.engine.state
    async with clients(player) as client:
        corrected = await client.post(
            "/player/tools/submit_action", json={**args, "emotion": "neutral"}
        )
        assert corrected.status_code == 422
        assert player.table.tools.turn_budget().snapshot().submits_left == 1
        assert player.table.engine.state == before
        assert (
            read_action_request(player.table.connection, "game", "input-owner") is None
        )


async def test_two_http_queries_wait_for_the_same_task_lock(player):
    tools = player.table.tools
    async with clients(player) as client:
        async with tools.acquire_lock():
            queued = asyncio.create_task(
                client.post("/player/tools/get_rules", json={})
            )
            assert tools.lock.locked()
        response = await queued
        assert response.status_code == 200
        assert not tools.lock.locked()


@pytest.mark.parametrize("body", ["{", "[]", "null", '"text"'])
async def test_bad_http_json_never_echoes_input(player, body):
    async with clients(player) as client:
        result = await client.post("/player/tools/get_rules", content=body)
        assert result.status_code == 400
        assert result.json() == {"detail": "Invalid request"}
