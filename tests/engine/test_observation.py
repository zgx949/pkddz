"""T-09：冻结玩家字段、真实事件投影与递归信息隔离性质。"""

import json
from collections.abc import Mapping

import pytest
from event_fixtures import (
    HANDS,
    append,
    changed,
    dealt_payload,
    event,
    farmer_win_events,
    landlord_win_events,
)
from hypothesis import given
from hypothesis import strategies as st
from observation_fixtures import (
    CURRENT_HAND_TEXTS,
    INITIAL_HAND_TEXTS,
    PRIVATE_MARKERS,
    REMAINING,
    forfeited_events,
    private_initial_events,
    replace_private_metadata,
    scenario_events,
    suspended_events,
    through,
)

from pkddz.engine import (
    Budget,
    ObservationError,
    Seat,
    build_observation,
    build_referee_view,
    fold,
)

OBSERVATION_KEYS = {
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
}
HISTORY_KEYS = {"turn_id", "seat", "text", "kind"}
MOVE_KEYS = {"seat", "text", "kind"}
BUDGET_KEYS = {"time_left_ms", "queries_left", "submits_left"}
FORBIDDEN_KEYS = {
    "hands",
    "card_ids",
    "seed",
    "future",
    "args",
    "raw",
    "taunt",
    "emotion",
    "reason",
    "request_id",
    "events",
    "result",
    "agents",
    "seat_map",
    "created",
    "deadline_ms",
    "game_clock_ms",
    "deal_id",
    "dealset_id",
    "prompt_version",
    "scores",
    "fault_agent",
    "detail",
    "payload",
    "main_rank",
}


def _walk_json(value, path=()):
    yield path, value
    if isinstance(value, Mapping):
        for key, item in value.items():
            yield from _walk_json(item, (*path, key))
    if isinstance(value, list):
        for index, item in enumerate(value):
            yield from _walk_json(item, (*path, index))


def _assert_player_wire(view):
    serialized = json.dumps(view, ensure_ascii=False)
    restored = json.loads(serialized)
    assert restored == view
    assert set(view) == OBSERVATION_KEYS
    assert set(view["cards_left"]) == {"0", "1", "2"}
    assert set(view["budget"]) == BUDGET_KEYS
    if view["last_move"] is not None:
        assert set(view["last_move"]) == MOVE_KEYS
    assert all(set(item) == HISTORY_KEYS for item in view["history"])
    keys = {path[-1] for path, _ in _walk_json(restored) if path}
    assert not keys & FORBIDDEN_KEYS
    assert all(marker not in serialized for marker in PRIVATE_MARKERS)
    assert "shocked" not in serialized
    # 不按数字子串误判 turn_id/预算为 ID，也不把 PASS 的 A 误判为泄露。
    assert set(_visible_rank_text(view)) <= set("3456789TJQKA2XD")
    assert all(type(item) is int for item in view["cards_left"].values())


def _visible_rank_text(view):
    texts = [view["my_hand"], view["bottom_cards"]]
    texts.extend(item["text"] for item in view["history"] if item["kind"] != "pass")
    if view["last_move"] is not None:
        texts.append(view["last_move"]["text"])
    return "".join(texts)


@pytest.mark.parametrize("seat", list(Seat))
def test_initial_three_seats_have_exact_own_hand_role_and_public_bottom(seat):
    state = fold(private_initial_events())
    view = build_observation(state, seat, budget=REMAINING)
    expected_roles = ("landlord", "farmer", "farmer")
    expected_teammates = (None, 2, 1)
    assert view["game_id"] == "game"
    assert view["turn_id"] == 1
    assert view["my_seat"] == seat
    assert view["my_role"] == expected_roles[seat]
    assert view["teammate_seat"] == expected_teammates[seat]
    assert view["landlord_seat"] == 0
    assert view["my_hand"] == INITIAL_HAND_TEXTS[seat]
    assert view["bottom_cards"] == "777"
    assert view["cards_left"] == {"0": 20, "1": 17, "2": 17}
    assert view["is_my_turn"] == (seat == Seat.LANDLORD)
    assert view["must_lead"] == (seat == Seat.LANDLORD)
    assert view["last_move"] is None
    assert view["history"] == []
    _assert_player_wire(view)


@pytest.mark.parametrize("seat", list(Seat))
def test_multiround_history_keeps_public_opponent_plays_and_every_pass(seat):
    state = fold(scenario_events())
    view = build_observation(state, seat, budget=REMAINING)
    assert view["my_hand"] == CURRENT_HAND_TEXTS[seat]
    assert view["cards_left"] == {"0": 19, "1": 16, "2": 15}
    assert view["bottom_cards"] == "777"
    assert view["turn_id"] == 9
    assert view["last_move"] is None
    assert [item["turn_id"] for item in view["history"]] == list(range(1, 9))
    assert [item["seat"] for item in view["history"]] == [0, 1, 2, 0, 1, 2, 0, 1]
    assert [item["text"] for item in view["history"]] == [
        "3",
        "8",
        "Q",
        "PASS",
        "PASS",
        "D",
        "PASS",
        "PASS",
    ]
    assert [item["kind"] for item in view["history"]] == [
        "single",
        "single",
        "single",
        "pass",
        "pass",
        "single",
        "pass",
        "pass",
    ]
    assert view["is_my_turn"] == (seat == Seat.FARMER_TWO)
    assert view["must_lead"] == (seat == Seat.FARMER_TWO)
    _assert_player_wire(view)


@pytest.mark.parametrize("seat", [Seat.LANDLORD, Seat.FARMER_ONE])
def test_private_joker_and_opponent_only_ranks_stay_hidden_until_played(seat):
    before = build_observation(fold(through("TurnStarted", 6)), seat, budget=REMAINING)
    after = build_observation(fold(scenario_events()), seat, budget=REMAINING)
    assert "D" not in _visible_rank_text(before)
    assert "D" in [item["text"] for item in after["history"]]
    assert "X" not in _visible_rank_text(after)
    assert "K" not in _visible_rank_text(after)
    assert "A" not in _visible_rank_text(after)
    _assert_player_wire(after)


@pytest.mark.parametrize("seat", list(Seat))
@pytest.mark.parametrize(
    "case",
    [
        ("TurnStarted", 2, 1, False, {"seat": 0, "kind": "single", "text": "3"}),
        ("TurnStarted", 4, 0, False, {"seat": 2, "kind": "single", "text": "Q"}),
        ("ActionPlayed", 4, None, False, {"seat": 2, "kind": "single", "text": "Q"}),
        ("ActionPlayed", 5, None, False, None),
        ("TurnStarted", 6, 2, True, None),
    ],
    ids=["follow", "opponent-last-play", "closed-turn", "two-passes", "new-lead"],
)
def test_turn_flags_and_last_move_follow_public_state(seat, case):
    kind, turn, active, lead, last_move = case
    view = build_observation(fold(through(kind, turn)), seat, budget=REMAINING)
    assert view["turn_id"] == turn
    assert view["is_my_turn"] == (seat == active)
    assert view["must_lead"] == (seat == active and lead)
    assert view["last_move"] == last_move
    _assert_player_wire(view)


@pytest.mark.parametrize("seat", list(Seat))
def test_suspended_and_resumed_views_preserve_cards_history_and_injected_budget(seat):
    events = suspended_events()
    paused = build_observation(fold(events), seat, budget=REMAINING)
    assert not paused["is_my_turn"]
    assert not paused["must_lead"]
    _assert_player_wire(paused)
    append(events, "TurnResumed", {"turn_id": 9})
    resumed = build_observation(fold(events), seat, budget=REMAINING)
    assert resumed == build_observation(fold(scenario_events()), seat, budget=REMAINING)
    paused.update(is_my_turn=resumed["is_my_turn"], must_lead=resumed["must_lead"])
    assert paused == resumed


@pytest.mark.parametrize("seat", list(Seat))
@pytest.mark.parametrize(
    "make_events", [forfeited_events, landlord_win_events, farmer_win_events]
)
def test_terminal_views_keep_private_results_hidden_and_empty_hand_is_empty_text(
    seat, make_events
):
    state = fold(make_events())
    view = build_observation(state, seat, budget=REMAINING)
    assert not view["is_my_turn"]
    assert not view["must_lead"]
    if not state.hands[seat]:
        assert view["my_hand"] == ""
    referee = build_referee_view(state, budget=REMAINING, agents={})
    assert referee["result"] == state.result.model_dump(mode="json")
    assert referee["hands"][str(seat)] == list(state.hands[seat])
    _assert_player_wire(view)


@pytest.mark.parametrize(
    "budget", [REMAINING, Budget(time_left_ms=0, queries_left=0, submits_left=0)]
)
def test_budget_is_required_and_copied_exactly_without_reverting_or_charging(budget):
    state = fold(scenario_events())
    original = state.turn.payload.budget.model_dump()
    view = build_observation(state, Seat.FARMER_TWO, budget=budget)
    assert view["budget"] == budget.model_dump()
    assert view["budget"] != original
    assert state.turn.payload.budget.model_dump() == original
    with pytest.raises(TypeError, match="budget"):
        build_observation(state, Seat.FARMER_TWO)
    with pytest.raises(ObservationError, match="预算"):
        build_referee_view(state, budget=None, agents={})


@pytest.mark.parametrize("seat", list(Seat))
@pytest.mark.parametrize("prefix", [1, 2], ids=["created", "dealt"])
def test_pre_turn_player_view_fails_explicitly_but_referee_can_inspect(seat, prefix):
    state = fold(private_initial_events()[:prefix])
    with pytest.raises(ObservationError, match="开始回合"):
        build_observation(state, seat, budget=REMAINING)
    referee = build_referee_view(state, budget=None, agents={})
    assert referee["turn_id"] is None
    assert referee["budget"] is None
    if prefix == 1:
        assert referee["hands"] is None
        assert referee["bottom_cards"] == []
    else:
        assert referee["hands"] == {
            "0": list(HANDS[0]),
            "1": list(HANDS[1]),
            "2": list(HANDS[2]),
        }
        assert referee["bottom_cards"] == [17, 18, 19]


@pytest.mark.parametrize("seat", [-1, 0, 3, True, "1", None, 1.0])
def test_invalid_internal_seats_do_not_index_or_select_another_hand(seat):
    with pytest.raises(ObservationError, match="Seat"):
        build_observation(fold(scenario_events()), seat, budget=REMAINING)


def test_referee_is_separate_full_information_and_detached_from_state_and_context():
    state = fold(scenario_events())
    agents = {"0": {"model_id": "PRIVATE-CONFIG", "params": {"levels": [2, 3]}}}
    referee = build_referee_view(state, budget=REMAINING, agents=agents)
    restored = json.loads(json.dumps(referee))
    assert restored == referee
    assert referee["status"] == "PLAYING"
    assert referee["hands"] == {
        "0": list(HANDS[0][1:]),
        "1": list(HANDS[1][1:]),
        "2": [card for card in HANDS[2] if card not in (37, 53)],
    }
    assert referee["bottom_cards"] == [17, 18, 19]
    assert referee["history"][0]["payload"]["card_ids"] == [0]
    assert referee["history"][0]["payload"]["taunt"] == "PRIVATE-TAUNT"
    assert referee["agents"] == agents
    assert referee["budget"] == REMAINING.model_dump()
    referee["hands"]["0"].clear()
    referee["history"][0]["payload"]["move"]["text"] = "PRIVATE-MUTATION"
    referee["agents"]["0"]["params"]["levels"].append(4)
    referee["budget"]["queries_left"] = 0
    assert state.hands[0] == HANDS[0][1:]
    assert state.history[0].payload.move.text == "3"
    assert agents["0"]["params"]["levels"] == [2, 3]
    assert REMAINING.queries_left == 7
    _assert_player_wire(build_observation(state, Seat.LANDLORD, budget=REMAINING))


@pytest.mark.parametrize("seat", list(Seat))
def test_projection_is_deterministic_and_output_mutation_cannot_change_inputs(seat):
    events = scenario_events()
    state = fold(events)
    before = tuple(item.model_dump_json() for item in events)
    first = build_observation(state, seat, budget=REMAINING)
    second = build_observation(fold(events), seat, budget=REMAINING)
    assert first == second
    first["history"][0]["text"] = "PRIVATE-MUTATION"
    first["cards_left"]["0"] = 0
    first["budget"]["time_left_ms"] = 0
    assert build_observation(state, seat, budget=REMAINING) == second
    assert tuple(item.model_dump_json() for item in events) == before
    assert state == fold(events)


@given(
    seat=st.sampled_from(tuple(Seat)),
    first=st.integers(0, 13),
    second=st.integers(0, 13),
)
def test_redistributing_hidden_opponent_cards_cannot_change_player_view(
    seat, first, second
):
    events = private_initial_events()
    before = build_observation(fold(events), seat, budget=REMAINING)
    opponents = [other for other in Seat if other != seat]
    hands = list(map(list, HANDS))
    left, right = opponents
    hands[left][first], hands[right][second] = hands[right][second], hands[left][first]
    events[1] = event("Dealt", dealt_payload(hands), seq=1)
    after = build_observation(fold(events), seat, budget=REMAINING)
    assert after == before
    _assert_player_wire(after)


@given(secret=st.text(min_size=1, max_size=20), seat=st.sampled_from(tuple(Seat)))
def test_arbitrary_nested_tool_arguments_and_rejected_text_are_noninterfering(
    secret, seat
):
    events = scenario_events()
    before = build_observation(fold(events), seat, budget=REMAINING)
    tool = events[3].payload.model_dump()
    tool["args"] = {
        "nested": [{"seed": secret, "hands": list(map(list, HANDS)), "future": [53]}]
    }
    events[3] = changed(events[3], payload=tool)
    rejected = events[4].payload.model_dump()
    rejected.update(raw=secret, message=secret)
    events[4] = changed(events[4], payload=rejected)
    events = replace_private_metadata(events, secret)
    assert build_observation(fold(events), seat, budget=REMAINING) == before


@pytest.mark.parametrize("seat", list(Seat))
def test_every_real_event_prefix_is_safe_and_private_records_do_not_change_view(seat):
    events = scenario_events()
    previous = None
    for count in range(1, len(events) + 1):
        state = fold(events[:count])
        if state.turn is None:
            with pytest.raises(ObservationError):
                build_observation(state, seat, budget=REMAINING)
            continue
        current = build_observation(state, seat, budget=REMAINING)
        _assert_player_wire(current)
        if events[count - 1].type in ("ToolCalled", "ActionRejected"):
            assert current == previous
        previous = current
