"""T22 跨局、跨席与隐藏手牌扰动的 HTTP/MCP 可见性验收。"""

from dataclasses import replace
from datetime import timedelta

import pytest
from tests.agents.tooling.tool_support import (
    HANDS,
    Accounts,
    initial_events,
    perturb_hidden,
)
from tests.server.http.player_support import PlayerHarness, clients, mcp_client

from pkddz.agents import PlayerTools
from pkddz.agents.mcp.mcp_access import PlayerAccess, PlayerAccessError
from pkddz.engine import GameEngine, Seat, fold
from pkddz.store import GameRecord, append_events, create_game


@pytest.fixture
def player(tmp_path):
    instance = PlayerHarness(tmp_path)
    yield instance
    instance.close()


async def test_tools_results_unchanged_when_opponent_private_hands_are_permuted(
    player, tmp_path
):
    other_path = tmp_path / "perturbed"
    other_path.mkdir()
    other = PlayerHarness(other_path, hands=perturb_hidden(HANDS, Seat.LANDLORD))
    try:
        original = await _visible_tools(player)
        perturbed = await _visible_tools(other)
        assert original == perturbed
    finally:
        other.close()


async def _visible_tools(player):
    async with clients(player) as client, mcp_client(client) as session:
        rules = await client.post("/player/tools/get_rules", json={})
        observation = await session.call_tool("get_observation", {})
        legal = await client.post(
            "/player/tools/list_legal_actions", json={"page_size": 200}
        )
        counter = await session.call_tool("get_card_counter", {})
        submitted = await session.call_tool(
            "submit_action", {"turn_id": 1, "request_id": "same-wire", "cards": "3"}
        )
        return [
            rules.json(),
            observation.structured_content,
            legal.json(),
            counter.structured_content,
            submitted.structured_content,
        ]


async def test_all_network_results_equal_direct_process_serialization(player, tmp_path):
    other_path = tmp_path / "process"
    other_path.mkdir()
    direct = PlayerHarness(other_path)
    try:
        actual = await _visible_tools(player)
        calls = [
            ("get_rules", {}),
            ("get_observation", {}),
            ("list_legal_actions", {"page_size": 200}),
            ("get_card_counter", {}),
            ("submit_action", {"turn_id": 1, "request_id": "same-wire", "cards": "3"}),
        ]
        expected = []
        for name, args in calls:
            expected.append(await direct.table.sessions[0].dispatch(name, args))
        assert actual == expected
    finally:
        direct.close()


def _other_runtime(player):
    connection = player.table.connection
    create_game(
        connection,
        GameRecord(
            id="other",
            track_id="track",
            deal_id="deal2",
            perm_idx=0,
            seat_map={"0": "a", "1": "b", "2": "c"},
        ),
    )
    events = [
        event.model_copy(update={"game_id": "other"}) for event in initial_events()
    ]
    fold(events)
    append_events(
        connection, "other", [event.model_dump(mode="json") for event in events]
    )
    accounts = Accounts(player.table.clock)
    engine = GameEngine(connection, "other", accounts.context)
    return PlayerTools(connection, engine, accounts.budget_for)


async def test_two_real_games_and_seats_are_bound_only_to_bearer(player):
    other = _other_runtime(player)
    other_sessions = tuple(other.session(seat) for seat in Seat)

    def runtime(game_id, seat):
        if game_id == "other":
            return other_sessions[seat]
        return player.runtime(game_id, seat)

    access = PlayerAccess(replace(player.access.config, runtime=runtime))
    token = access.issue(
        "other", Seat.FARMER_TWO, player.clock.now + timedelta(hours=1)
    )
    player.mcp.access = access
    async with clients(player) as client, mcp_client(client) as session:
        own = await client.post("/player/tools/get_observation", json={})
        assert own.json()["game_id"] == "game" and own.json()["my_seat"] == 0
        client.headers["Authorization"] = f"Bearer {token}"
        visible = (await session.call_tool("get_observation", {})).structured_content
        assert visible["game_id"] == "other" and visible["my_seat"] == 2
        denied = await client.post(
            "/player/tools/get_observation", json={"game_id": "game", "seat": 0}
        )
        assert denied.status_code == 422
        assert player.table.tools.turn_budget().snapshot().queries_left == 15
        assert other.off_turn_queries(other_sessions[2]).remaining() == 8


@pytest.mark.parametrize("wrong", ["game", "seat", "fresh_session"])
def test_untrusted_provider_identity_and_fresh_sessions_are_rejected(player, wrong):
    choices = [player.table.sessions[0]]

    def runtime(_game, _seat):
        return choices[0]

    access = PlayerAccess(replace(player.access.config, runtime=runtime))
    access.authenticate(player.auth()["Authorization"])
    if wrong == "seat":
        choices[0] = player.table.sessions[1]
    elif wrong == "fresh_session":
        choices[0] = player.table.tools.session(Seat.LANDLORD)
    else:
        other = _other_runtime(player)
        choices[0] = other.session(Seat.LANDLORD)
    with pytest.raises(PlayerAccessError) as error:
        access.authenticate(player.auth()["Authorization"])
    assert error.value.status == 503
