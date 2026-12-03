"""T17 五工具契约、可信会话、固定分页排序、真实动作与隐私验证。"""

import asyncio
import json
from dataclasses import FrozenInstanceError

import pytest
from pydantic import ValidationError
from tests.agents.tooling.tool_support import HANDS, Table, perturb_hidden

from pkddz.agents.tooling.tools import (
    TOOL_DEFINITIONS,
    ListLegalActionsArgs,
    PlayerSession,
    PlayerTools,
    SubmitActionArgs,
    SubmitActionResult,
)
from pkddz.core import PatternKind, RulesConfig, legal_moves, parse
from pkddz.engine import GameBoundaryError, Seat, ToolCalled, fold
from pkddz.store import read_action_request


@pytest.fixture
def table(tmp_path):
    instance = Table(tmp_path / "tools.db")
    yield instance
    instance.close()


def test_five_definitions_have_only_frozen_parameters_and_responses():
    assert [definition.name for definition in TOOL_DEFINITIONS] == [
        "get_rules",
        "get_observation",
        "list_legal_actions",
        "get_card_counter",
        "submit_action",
    ]
    for definition in TOOL_DEFINITIONS:
        schema = definition.parameters.model_json_schema()
        assert schema["additionalProperties"] is False
        assert "seat" not in schema["properties"]
        assert "game_id" not in schema["properties"]
        assert definition.result.model_json_schema()
        with pytest.raises(ValidationError):
            definition.parameters.model_validate({"seat": 1})


@pytest.mark.parametrize("seat", list(Seat))
async def test_all_queries_and_complete_first_observation(table, seat):
    session = table.sessions[seat]
    first = session.observation()
    observed = await session.dispatch("get_observation", {})
    assert set(observed) == set(first.model_dump())
    assert observed["my_seat"] == seat
    assert len(observed["my_hand"]) == (20, 17, 17)[seat]
    assert observed["is_my_turn"] is (seat == Seat.LANDLORD)
    rules = await session.dispatch("get_rules", {})
    assert set(rules) == {
        "rules_version",
        "rules_config",
        "scoring",
        "budget_policy",
        "text",
    }
    assert "16" in rules["budget_policy"] and "10" in rules["budget_policy"]
    legal = await session.dispatch("list_legal_actions", {})
    assert legal["page"] == 1 and legal["page_size"] == 50
    assert "不代表优劣" in legal["order_note"]
    counter = await session.dispatch("get_card_counter", {})
    assert sum(counter["played"].values()) == 0
    assert sum(counter["unseen_by_me"].values()) == 54 - len(observed["my_hand"])
    assert fold(table.engine.state.events) == table.engine.state


async def test_first_full_observation_suffices_for_direct_submit(table):
    session = table.sessions[0]
    observed = session.observation()
    result = await session.dispatch(
        "submit_action",
        {
            "turn_id": observed.turn_id,
            "request_id": "first",
            "cards": observed.my_hand[0],
        },
    )
    assert result["ok"] is True
    assert set(result) == {"ok", "move", "game_over"}
    assert table.tools.turn_budget().snapshot().queries_left == 16
    original = table.accounts.accounts[1].snapshot()
    assert original.queries_left == 16 and original.submits_left == 1
    assert [event.type for event in table.engine.state.events[-3:]] == [
        "ToolCalled",
        "ActionPlayed",
        "TurnStarted",
    ]


def test_session_identity_is_trusted_and_immutable(table):
    with pytest.raises(GameBoundaryError):
        PlayerSession("other", Seat.LANDLORD, table.tools)
    with pytest.raises(GameBoundaryError):
        table.tools.session(0)
    with pytest.raises(FrozenInstanceError):
        table.sessions[0].seat = Seat.FARMER_ONE


def test_runtime_rejects_cross_database_assembly(table, tmp_path):
    other = Table(tmp_path / "other.db", hands=perturb_hidden(HANDS, Seat.LANDLORD))
    try:
        with pytest.raises(GameBoundaryError, match="同一真实事件流"):
            PlayerTools(table.connection, other.engine, table.accounts.budget_for)
    finally:
        other.close()


@pytest.mark.parametrize(
    "payload",
    [
        {"page": 0},
        {"page_size": 0},
        {"page_size": 201},
        {"page": True},
        {"page_size": "50"},
        {"kind": "recommended"},
        {"seat": 2},
    ],
)
def test_paging_rejects_invalid_values(payload):
    with pytest.raises(ValidationError):
        ListLegalActionsArgs.model_validate(payload)


async def test_page_200_filter_total_and_summary_use_core_order(tmp_path):
    hand = (0, 1, 2, 4, 5, 6, 8, 9, 10, 12, 13, 14, 16, 17, 18, 20, 21, 24, 25, 28)
    remaining = tuple(card for card in range(54) if card not in hand)
    table = Table(tmp_path / "pages.db", hands=(hand, remaining[:17], remaining[17:]))
    try:
        observed = table.sessions[0].observation()
        expected = legal_moves(parse(observed.my_hand), None, RulesConfig())
        assert len(expected) > 200
        first = await table.sessions[0].dispatch(
            "list_legal_actions", {"page_size": 200}
        )
        second = await table.sessions[0].dispatch(
            "list_legal_actions", {"page": 2, "page_size": 200}
        )
        assert first["actions"] + second["actions"] == [
            {"kind": move.kind.value, "text": move.text} for move in expected[:400]
        ]
        assert first["total"] == len(expected)
        assert sum(first["kinds_summary"].values()) == len(expected)
        filtered = await table.sessions[0].dispatch(
            "list_legal_actions", {"kind": "plane_with_singles", "page_size": 200}
        )
        selected = [
            move for move in expected if move.kind == PatternKind.PLANE_WITH_SINGLES
        ]
        assert filtered["total"] == len(selected)
        assert filtered["kinds_summary"] == {"plane_with_singles": len(selected)}
        empty = await table.sessions[0].dispatch("list_legal_actions", {"page": 999})
        assert empty["actions"] == [] and empty["total"] == len(expected)
    finally:
        table.close()


async def test_counter_pass_bottom_and_public_history_no_double_subtraction(table):
    await table.submit(0, "7")
    await table.submit(1, "PASS")
    await table.submit(2, "PASS")
    for session in table.sessions:
        counter = await session.dispatch("get_card_counter", {})
        observed = session.observation()
        assert counter["played"]["7"] == 1
        assert sum(counter["played"].values()) == 1
        assert sum(counter["unseen_by_me"].values()) == 54 - len(observed.my_hand) - 1
        assert len(observed.history) == 3
        assert _history_texts(observed) == ["7", "PASS", "PASS"]


def _history_texts(observed):
    return [entry.text for entry in observed.history]


@pytest.mark.parametrize("seat", list(Seat))
async def test_hidden_opponent_permutation_cannot_change_any_query(tmp_path, seat):
    first = Table(tmp_path / "first.db")
    second = Table(tmp_path / "second.db", hands=perturb_hidden(HANDS, seat))
    try:
        for definition in TOOL_DEFINITIONS[:-1]:
            left = await first.sessions[seat].dispatch(definition.name, {})
            right = await second.sessions[seat].dispatch(definition.name, {})
            assert left == right
    finally:
        first.close()
        second.close()


async def test_submit_truncates_filters_and_never_observes_presentation(table):
    result = await table.sessions[0].dispatch(
        "submit_action",
        {
            "turn_id": 1,
            "request_id": "show",
            "cards": "3",
            "taunt": "傻逼" + "演" * 60,
            "reason": "FUCK" + "理" * 60,
            "emotion": "smug",
        },
    )
    assert result["ok"]
    played = table.engine.state.history[-1].payload
    assert "傻逼" not in played.taunt and "FUCK" not in played.reason
    assert len(played.taunt) <= 30 and len(played.reason) <= 40
    for session in table.sessions:
        wire = json.dumps(
            session.observation().model_dump(mode="json"), ensure_ascii=False
        )
        assert "演" not in wire and "理" not in wire and "smug" not in wire
        assert "taunt" not in wire and "card_ids" not in wire


@pytest.mark.parametrize(
    "updates",
    [
        {"emotion": "evil"},
        {"request_id": "r" * 65},
        {"turn_id": True},
        {"cards": 3},
        {"seat": 2},
        {"skip_budget": True},
    ],
)
def test_submit_rejects_unknown_identity_bypass_and_invalid_types(updates):
    with pytest.raises(ValidationError):
        SubmitActionArgs.model_validate(
            {"turn_id": 1, "request_id": "id", "cards": "3", **updates}
        )


async def test_concurrent_owner_replay_charges_and_records_exactly_once(table):
    requests = [table.submit(0, "3333", "same") for _ in range(12)]
    results = await asyncio.gather(*requests)
    assert sum(result.get("duplicate", False) for result in results) == 11
    assert all(result["move"] == results[0]["move"] for result in results)
    assert table.accounts.accounts[1].snapshot().submits_left == 1
    assert (
        sum(isinstance(event, ToolCalled) for event in table.engine.state.events) == 1
    )
    assert "duplicate" not in read_action_request(table.connection, "game", "same")
    replay = SubmitActionResult.model_validate(results[-1])
    assert replay.model_dump(mode="json")["duplicate"] is True


async def test_cross_seat_success_collision_reveals_no_move_or_duplicate(table):
    await table.submit(0, "3333", "secret")
    before = table.engine.state
    account = table.tools.turn_budget()
    for session in table.sessions[1:]:
        response = await session.dispatch(
            "submit_action",
            {
                "turn_id": 999,
                "request_id": "secret",
                "cards": "?",
            },
        )
        assert response["reason_code"] == "NOT_YOUR_TURN"
        assert "move" not in response and "duplicate" not in response
        assert "3333" not in json.dumps(response)
    assert table.engine.state == before
    assert account.snapshot().submits_left == 2


def test_q018_models_have_optional_strict_boolean_and_exact_serialization():
    schema = SubmitActionResult.model_json_schema()
    for name in ("SubmitActionSuccess", "SubmitActionFailure"):
        definition = schema["$defs"][name]
        assert definition["properties"]["duplicate"]["default"] is False
        assert definition["properties"]["duplicate"]["type"] == "boolean"
        assert "duplicate" not in definition["required"]
    raw = {
        "ok": False,
        "reason_code": "STALE_TURN",
        "message": "旧回合",
        "attempts_left": 1,
    }
    assert SubmitActionResult.model_validate(raw).model_dump(mode="json") == raw
    with pytest.raises(ValidationError):
        SubmitActionResult.model_validate({**raw, "duplicate": None})
    with pytest.raises(ValidationError):
        SubmitActionResult.model_validate({**raw, "duplicate": 1})
