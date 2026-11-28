"""T-19：真实建局观测、实时预算、版本与纯渲染隔离验收。"""

import json
from dataclasses import FrozenInstanceError, asdict, replace
from itertools import product

import pytest
from pydantic import TypeAdapter, ValidationError

from pkddz.agents.prompts import PromptContext, load_prompts
from pkddz.core import RulesConfig
from pkddz.engine import (
    Budget,
    CallKind,
    CallOutcome,
    Event,
    GameCreated,
    Seat,
    TurnBudget,
    build_observation,
    build_referee_view,
    fold,
)

EVENT_ADAPTER = TypeAdapter(Event)
INITIAL = Budget(time_left_ms=120000, queries_left=16, submits_left=2)
PRIVATE = "PRIVATE-T19-SECRET"
HANDS = (tuple(range(20)), tuple(range(20, 37)), tuple(range(37, 54)))


def _append(events, kind, payload, *, game_id="game"):
    item = EVENT_ADAPTER.validate_python(
        {
            "game_id": game_id,
            "seq": len(events),
            "type": kind,
            "ts": "2026-11-28T00:00:00Z",
            "game_clock_ms": len(events) * 10,
            "payload": payload,
        }
    )
    events.append(item)


def _initial_events(game_id="game"):
    events = []
    _append(
        events,
        "GameCreated",
        {
            "deal_id": PRIVATE,
            "dealset_id": PRIVATE,
            "perm_idx": 0,
            "seat_map": dict.fromkeys(("0", "1", "2"), PRIVATE),
            "rules_version": "r1",
            "rules_config": asdict(RulesConfig()),
            "prompt_version": load_prompts().version,
        },
        game_id=game_id,
    )
    _append(
        events,
        "Dealt",
        {"hands": HANDS, "bottom": HANDS[0][-3:], "landlord_seat": 0},
        game_id=game_id,
    )
    _start(events, 1, Seat.LANDLORD)
    return events


def _start(events, turn_id, seat):
    state = fold(events)
    previous = None
    if state.last_move is not None:
        previous = state.last_move.model_dump(mode="json")
    _append(
        events,
        "TurnStarted",
        {
            "turn_id": turn_id,
            "seat": seat,
            "lead": previous is None,
            "prev_move": previous,
            "prev_seat": state.last_seat,
            "deadline_ms": 120000,
            "budget": INITIAL.model_dump(),
        },
        game_id=events[0].game_id,
    )


def _play(events, turn_id, seat, *, is_pass=False):
    move = {"kind": "single", "text": "3", "main_rank": 0, "length": 1}
    cards = (0,)
    if is_pass:
        move = {"kind": "pass", "text": "PASS", "main_rank": -1, "length": 1}
        cards = ()
    _append(
        events,
        "ActionPlayed",
        {
            "turn_id": turn_id,
            "seat": seat,
            "request_id": f"{PRIVATE}-{turn_id}",
            "move": move,
            "card_ids": cards,
            "taunt": PRIVATE,
            "emotion": "shocked",
            "reason": PRIVATE,
        },
        game_id=events[0].game_id,
    )


def _progressed_events():
    events = _initial_events()
    _append(
        events,
        "ToolCalled",
        {
            "turn_id": 1,
            "seat": 0,
            "tool": "submit_action",
            "args": {"seed": PRIVATE, "hands": list(map(list, HANDS))},
            "ok": False,
            "ms": 100,
        },
    )
    _append(
        events,
        "ActionRejected",
        {
            "turn_id": 1,
            "seat": 0,
            "request_id": PRIVATE,
            "raw": PRIVATE,
            "reason_code": "PARSE_ERROR",
            "message": PRIVATE,
            "attempts_left": 1,
        },
    )
    _play(events, 1, Seat.LANDLORD)
    _start(events, 2, Seat.FARMER_ONE)
    _play(events, 2, Seat.FARMER_ONE, is_pass=True)
    _start(events, 3, Seat.FARMER_TWO)
    return events


def _context(observation, *, budget=INITIAL, rules=None):
    if rules is None:
        rules = RulesConfig()
    return PromptContext(
        game_id=observation["game_id"],
        turn_id=observation["turn_id"],
        seat=Seat(observation["my_seat"]),
        rules_config=rules,
        budget=budget,
    )


def _json_block(message):
    return json.loads(message.split("```json\n", 1)[1].split("\n```", 1)[0])


@pytest.mark.parametrize("seat", list(Seat))
@pytest.mark.parametrize("events_factory", [_initial_events, _progressed_events])
def test_first_turn_message_contains_exact_complete_real_observation(
    seat, events_factory
):
    state = fold(events_factory())
    observation = build_observation(state, seat, budget=INITIAL)
    rendered = load_prompts().render(observation, context=_context(observation))
    assert _json_block(rendered.turn) == observation
    assert _json_block(rendered.system) == asdict(RulesConfig())
    assert PRIVATE not in rendered.system + rendered.turn
    assert set(_json_block(rendered.turn)) == set(observation)
    if seat != Seat.FARMER_ONE:
        assert "88889999TTTTJJJJQ" not in rendered.turn
    if seat != Seat.FARMER_TWO:
        assert "QQQKKKKAAAA2222XD" not in rendered.turn
    if events_factory is _progressed_events:
        assert [entry["text"] for entry in observation["history"]] == ["3", "PASS"]
        assert observation["last_move"] == {"seat": 0, "kind": "single", "text": "3"}


def test_version_is_written_into_real_created_event_and_survives_fold():
    events = _initial_events()
    created = events[0]
    assert isinstance(created, GameCreated)
    restored = GameCreated.model_validate_json(created.model_dump_json())
    state = fold([restored, *events[1:]])
    observation = build_observation(state, Seat.LANDLORD, budget=INITIAL)
    rendered = load_prompts().render(observation, context=_context(observation))
    assert restored.payload.prompt_version == rendered.version == "v1"
    assert state.created.payload.prompt_version == rendered.version
    assert state.created.model_dump(mode="json")["payload"]["prompt_version"] == "v1"


def test_real_live_budget_overrides_start_snapshot_and_platform_pause_costs_nothing():
    now = [1000]
    account = TurnBudget(lambda: now[0])
    now[0] = 4000
    account.reserve("query", CallKind.QUERY)
    account.commit("query", CallOutcome.SUCCESS, reason="completed")
    latest = account.snapshot()
    state = fold(_initial_events())
    observation = build_observation(state, Seat.LANDLORD, budget=INITIAL)
    template = load_prompts()
    first = template.render(observation, context=_context(observation, budget=latest))
    assert _json_block(first.turn)["budget"] == {
        "time_left_ms": 117000,
        "queries_left": 15,
        "submits_left": 2,
    }
    account.reserve("platform", CallKind.QUERY)
    now[0] = 6000
    account.suspend()
    now[0] = 9000
    account.rollback("platform", reason="HTTP 429")
    second = template.render(
        observation, context=_context(observation, budget=account.snapshot())
    )
    assert first == second
    assert observation["budget"] == INITIAL.model_dump()
    assert state.turn.payload.budget == INITIAL


@pytest.mark.parametrize("flags", list(product((False, True), repeat=4)))
def test_actual_rule_switches_are_rendered_without_assuming_defaults(flags):
    rules = RulesConfig("r-test", *flags)
    observation = build_observation(
        fold(_initial_events()), Seat.LANDLORD, budget=INITIAL
    )
    rendered = load_prompts().render(
        observation, context=_context(observation, rules=rules)
    )
    assert _json_block(rendered.system) == asdict(rules)
    assert "true=允许，false=禁止" in rendered.system


@pytest.mark.parametrize("version", ["v0", "v2", "../v1", "v1/system.md", ""])
def test_only_published_exact_version_can_be_loaded(version):
    with pytest.raises(ValueError, match="未发布"):
        load_prompts(version)


@pytest.mark.parametrize(
    "changes", [{"game_id": "other"}, {"turn_id": 2}, {"seat": Seat.FARMER_ONE}]
)
def test_context_binding_rejects_wrong_game_turn_or_seat(changes):
    observation = build_observation(
        fold(_initial_events()), Seat.LANDLORD, budget=INITIAL
    )
    context = replace(_context(observation), **changes)
    with pytest.raises(ValueError, match="不一致"):
        load_prompts().render(observation, context=context)


@pytest.mark.parametrize(
    "key",
    [
        "game_id",
        "turn_id",
        "my_seat",
        "my_role",
        "landlord_seat",
        "teammate_seat",
        "my_hand",
        "bottom_cards",
        "cards_left",
        "is_my_turn",
        "must_lead",
        "last_move",
        "history",
        "budget",
    ],
)
def test_incomplete_observation_is_rejected(key):
    observation = build_observation(
        fold(_initial_events()), Seat.LANDLORD, budget=INITIAL
    )
    context = _context(observation)
    observation.pop(key)
    with pytest.raises(ValidationError, match="Field required"):
        load_prompts().render(observation, context=context)


@pytest.mark.parametrize("key", ["seed", "hands", "agents", "taunt", "events"])
def test_private_top_level_extensions_are_rejected(key):
    observation = build_observation(
        fold(_initial_events()), Seat.LANDLORD, budget=INITIAL
    )
    contaminated = {**observation, key: PRIVATE}
    with pytest.raises(ValidationError, match="Extra inputs"):
        load_prompts().render(contaminated, context=_context(observation))


@pytest.mark.parametrize("target", ["history", "last_move", "budget", "cards_left"])
def test_nested_private_extensions_are_rejected(target):
    observation = build_observation(
        fold(_progressed_events()), Seat.FARMER_TWO, budget=INITIAL
    )
    context = _context(observation)
    if target == "history":
        observation[target][0]["taunt"] = PRIVATE
    else:
        observation[target]["seed"] = PRIVATE
    with pytest.raises(ValidationError):
        load_prompts().render(observation, context=context)


def test_referee_view_and_whole_state_cannot_enter_rendering():
    state = fold(_initial_events())
    observation = build_observation(state, Seat.LANDLORD, budget=INITIAL)
    referee = build_referee_view(state, budget=INITIAL, agents={"secret": PRIVATE})
    for unsafe in (referee, state):
        with pytest.raises(ValidationError):
            load_prompts().render(unsafe, context=_context(observation))


def test_nested_input_and_output_mutation_cannot_change_prior_rendering():
    state = fold(_progressed_events())
    observation = build_observation(state, Seat.FARMER_TWO, budget=INITIAL)
    context = _context(observation)
    rendered = load_prompts().render(observation, context=context)
    original_text = rendered.turn
    decoded = _json_block(rendered.turn)
    decoded["history"][0]["text"] = "D"
    decoded["cards_left"]["0"] = 0
    observation["history"][0]["text"] = "4"
    observation["cards_left"]["0"] = 18
    observation["budget"]["queries_left"] = 0
    assert rendered.turn == original_text
    assert _json_block(rendered.turn)["history"][0]["text"] == "3"
    assert _json_block(rendered.turn)["cards_left"]["0"] == 19
    assert load_prompts().render(observation, context=context) != rendered
    with pytest.raises(FrozenInstanceError):
        rendered.turn = "changed"
    assert rendered.turn == original_text


def test_instances_games_and_later_real_state_do_not_share_history():
    template = load_prompts()
    first_state = fold(_initial_events())
    first = build_observation(first_state, Seat.LANDLORD, budget=INITIAL)
    first_context = _context(first)
    original = template.render(first, context=first_context)
    later = build_observation(
        fold(_progressed_events()), Seat.FARMER_TWO, budget=INITIAL
    )
    template.render(later, context=_context(later))
    other = build_observation(
        fold(_initial_events("other")), Seat.LANDLORD, budget=INITIAL
    )
    other_rendered = template.render(other, context=_context(other))
    assert _json_block(other_rendered.turn)["history"] == []
    assert _json_block(original.turn)["history"] == []
    assert original == template.render(first, context=first_context)
    assert original == load_prompts().render(first, context=first_context)
    assert _json_block(other_rendered.turn)["game_id"] == "other"


def test_data_is_json_escaped_and_substitution_is_not_recursive():
    game_id = '局"\n```<tag>& ${rules_json}'
    observation = build_observation(
        fold(_initial_events(game_id)), Seat.LANDLORD, budget=INITIAL
    )
    rendered = load_prompts().render(observation, context=_context(observation))
    assert _json_block(rendered.turn)["game_id"] == game_id
    assert rendered.turn.count("```json") == 1
    assert rendered.turn.count("```") == 2
    assert "<tag>" not in rendered.turn
    assert "${rules_json}" in rendered.turn


def test_chinese_protocol_contains_frozen_tools_rules_and_no_duplicate_wire_field():
    system = load_prompts().system
    names = (
        "get_rules",
        "get_observation",
        "list_legal_actions",
        "get_card_counter",
        "submit_action",
    )
    assert all(name in system for name in names)
    assert "排序不代表优劣" in system
    assert "单翅膀按张数计，可同点" in system
    assert "同点四张不能拆成两对" in system
    assert "先取裸飞机，再取飞机带单、飞机带对" in system
    assert "次数和时间均不扣选手预算" in system
    assert "首次非法允许纠正一次" in system
    assert "DUPLICATE" not in system
    assert "duplicate" not in system
    assert PRIVATE not in system
