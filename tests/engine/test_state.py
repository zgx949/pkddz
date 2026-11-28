"""合法序列、回放 / 增量一致性、守恒及错误事件边界。"""

from dataclasses import FrozenInstanceError, replace

import pytest
from event_fixtures import (
    EVENT_ADAPTER,
    HANDS,
    append,
    append_pass,
    assert_conservation,
    created_payload,
    dealt_payload,
    event,
    farmer_win_events,
    finished_payload,
    forfeited_payload,
    initial_events,
    invalid_deals,
    invalid_streams,
    landlord_win_events,
    played_payload,
    rejected_payload,
    start_payload,
    wire,
)
from hypothesis import given
from hypothesis import strategies as st

from pkddz.core import CardId, RulesConfig, card_id_to_rank, classify, parse
from pkddz.engine.events import GameFinished, Seat
from pkddz.engine.state import FoldError, GameStatus, apply, fold


def test_created_and_dealt_lifecycle():
    events = initial_events()
    created = fold(events[:1])
    assert created.status == GameStatus.CREATED
    assert created.hands is None
    assert created.played == ()
    dealt = apply(created, events[1])
    assert dealt.status == GameStatus.DEALT
    assert dealt.hands == HANDS
    assert tuple(map(len, dealt.hands)) == (20, 17, 17)
    assert dealt.bottom == (17, 18, 19)
    assert_conservation(dealt)


@pytest.mark.parametrize("make_events", [landlord_win_events, farmer_win_events])
def test_full_games_end_with_expected_side_and_immutable_prefixes(make_events):
    events = make_events()
    serialized = tuple(item.model_dump_json() for item in events)
    previous = None
    for index, item in enumerate(events):
        before = previous
        previous = apply(previous, item)
        assert previous == fold(events[: index + 1])
        if previous.hands is not None:
            assert_conservation(previous)
        if before is not None:
            assert before.events == tuple(events[:index])
    assert previous.status == GameStatus.FINISHED
    assert previous.result == events[-1]
    assert not previous.turn_open
    assert tuple(item.model_dump_json() for item in events) == serialized
    assert fold(events) == fold(tuple(events))
    restored = [EVENT_ADAPTER.validate_json(item) for item in serialized]
    assert fold(restored) == previous


def test_two_passes_return_lead_to_last_player_and_keep_pass_history():
    events = initial_events()
    append(events, "ActionPlayed", played_payload())
    append_pass(events, 2, 1, "3")
    one_pass = fold(events)
    assert one_pass.passes == 1
    assert one_pass.last_move.text == "3"
    append_pass(events, 3, 2, "3")
    state = fold(events)
    assert state.next_seat == Seat.LANDLORD
    assert state.last_move is None
    assert state.last_seat is None
    assert state.passes == 0
    assert [item.payload.move.text for item in state.history] == ["3", "PASS", "PASS"]
    assert state.played == (0,)
    append(events, "TurnStarted", start_payload(4))
    assert fold(events).turn.payload.lead is True


def test_intervening_play_resets_pass_count_and_replaces_last_move():
    events = initial_events()
    append(events, "ActionPlayed", played_payload())
    append_pass(events, 2, 1, "3")
    append(events, "TurnStarted", start_payload(3, 2, wire("3"), 0))
    append(events, "ActionPlayed", played_payload(3, 2, "Q", (37,)))
    state = fold(events)
    assert state.last_seat == Seat.FARMER_TWO
    assert state.last_move.text == "Q"
    assert state.passes == 0
    assert state.next_seat == Seat.LANDLORD


def test_tool_rejection_suspend_resume_preserve_cards_and_turn():
    events = initial_events()
    before = fold(events)
    append(events, "ActionRejected", rejected_payload())
    append(
        events,
        "ToolCalled",
        {
            "turn_id": 1,
            "seat": 2,
            "tool": "get_observation",
            "args": {},
            "ok": False,
            "ms": 5,
        },
    )
    append(
        events, "TurnSuspended", {"turn_id": 1, "cause": "manual", "detail": "pause"}
    )
    suspended = fold(events)
    assert suspended.status == GameStatus.SUSPENDED
    assert suspended.hands is before.hands
    assert suspended.turn == before.turn
    append(events, "TurnResumed", {"turn_id": 1})
    resumed = fold(events)
    assert resumed.status == GameStatus.PLAYING
    assert resumed.turn == before.turn
    assert resumed.turn.payload.budget == before.turn.payload.budget
    append(events, "ActionPlayed", played_payload())
    assert fold(events).played == (0,)


@pytest.mark.parametrize("fault_seat", [0, 1, 2])
@pytest.mark.parametrize(
    "cause", ["illegal_twice", "timeout", "tool_budget", "no_submit"]
)
def test_external_forfeit_preserves_result_without_executing_penalty(fault_seat, cause):
    events = initial_events()
    payload = forfeited_payload(fault_seat)
    payload.update(cause=cause, scores=(9, -3, -6))
    append(events, "GameForfeited", payload)
    state = fold(events)
    assert state.status == GameStatus.FORFEITED
    assert state.result.payload.scores == (9, -3, -6)
    assert state.hands == HANDS
    assert_conservation(state)


def test_finish_records_scores_and_factors_verbatim():
    events = landlord_win_events()
    payload = finished_payload()
    payload.update(scores=(8, -4, -4), bombs=90, rockets=7, anti_spring=True)
    events[-1] = event("GameFinished", payload, seq=len(events) - 1)
    result = fold(events).result
    assert isinstance(result, GameFinished)
    assert result.payload.scores == (8, -4, -4)
    assert result.payload.bombs == 90
    assert result.payload.rockets == 7
    assert result.payload.anti_spring is True


@pytest.mark.parametrize("case", invalid_streams(initial_events()))
def test_stream_rejects_missing_reordered_and_cross_game_events(case):
    events = initial_events()
    with pytest.raises(FoldError):
        fold(invalid_streams(events)[case])


@pytest.mark.parametrize("case", invalid_deals())
def test_invalid_deal_rejected(case):
    raw = dealt_payload()
    raw.update(invalid_deals()[case])
    with pytest.raises(FoldError):
        fold([event("GameCreated", created_payload()), event("Dealt", raw, seq=1)])


@pytest.mark.parametrize(
    "changes",
    [
        {"seat": 1},
        {"turn_id": 0},
        {"lead": False},
        {"prev_move": wire("3")},
        {"prev_seat": 1},
    ],
)
def test_turn_started_must_match_expected_context(changes):
    events = initial_events()[:2]
    append(events, "TurnStarted", {**start_payload(), **changes})
    if changes == {"turn_id": 0}:
        assert fold(events).turn.payload.turn_id == 0
        return
    with pytest.raises(FoldError):
        fold(events)


@pytest.mark.parametrize(
    "changes", [{"turn_id": 2}, {"seat": 1}, {"card_ids": (4,)}, {"card_ids": (20,)}]
)
def test_play_requires_current_turn_owner_and_matching_physical_cards(changes):
    events = initial_events()
    append(events, "ActionPlayed", {**played_payload(), **changes})
    with pytest.raises(FoldError):
        fold(events)


@pytest.mark.parametrize("text", ["PASS", "!", "34", "000", " 3"])
def test_bad_or_noncanonical_move_text_rejected(text):
    payload = played_payload()
    payload["move"] = {**wire("3"), "text": text}
    if text == "PASS":
        payload.update(move=wire("PASS"), card_ids=())
    with pytest.raises(FoldError):
        fold([*initial_events(), event("ActionPlayed", payload, seq=3)])


@pytest.mark.parametrize("changes", [{"kind": "pair"}, {"main_rank": 2}, {"length": 2}])
def test_move_metadata_must_match_classify(changes):
    payload = played_payload()
    payload["move"].update(changes)
    with pytest.raises(FoldError, match="classify"):
        fold([*initial_events(), event("ActionPlayed", payload, seq=3)])


def test_duplicate_owned_card_ids_are_rejected_even_with_matching_counts():
    payload = played_payload(text="33", card_ids=(0, 0))
    with pytest.raises(FoldError, match="重复"):
        fold([*initial_events(), event("ActionPlayed", payload, seq=3)])


def test_opponents_card_with_same_rank_is_still_not_owned():
    events = initial_events()
    append(events, "ActionPlayed", played_payload())
    append(events, "TurnStarted", start_payload(2, 1, wire("3"), 0))
    with pytest.raises(FoldError, match="不属于"):
        fold([*events, event("ActionPlayed", played_payload(2, 1, "Q", (37,)), seq=5)])


def test_must_beat_and_previously_played_card_cannot_be_reused():
    events = initial_events()
    append(events, "ActionPlayed", played_payload(text="3333", card_ids=(0, 1, 2, 3)))
    append(events, "TurnStarted", start_payload(2, 1, wire("3333"), 0))
    with pytest.raises(FoldError, match="压不过"):
        fold([*events, event("ActionPlayed", played_payload(2, 1, "8", (20,)), seq=5)])
    events = initial_events()
    append(events, "ActionPlayed", played_payload())
    append_pass(events, 2, 1, "3")
    append_pass(events, 3, 2, "3")
    append(events, "TurnStarted", start_payload(4))
    with pytest.raises(FoldError, match="不属于"):
        fold([*events, event("ActionPlayed", played_payload(4), seq=len(events))])


@pytest.mark.parametrize(
    "kind,payload",
    [
        ("Dealt", dealt_payload()),
        ("TurnStarted", start_payload(2)),
        ("TurnResumed", {"turn_id": 1}),
        ("GameFinished", finished_payload()),
    ],
)
def test_illegal_transitions_from_open_turn(kind, payload):
    with pytest.raises(FoldError):
        fold([*initial_events(), event(kind, payload, seq=3)])


def test_suspend_rejects_actions_double_pause_and_wrong_resume():
    events = initial_events()
    append(events, "TurnSuspended", {"turn_id": 1, "cause": "manual", "detail": ""})
    invalid = [
        event("ActionPlayed", played_payload(), seq=4),
        event("TurnSuspended", {"turn_id": 1, "cause": "manual", "detail": ""}, seq=4),
        event("TurnResumed", {"turn_id": 2}, seq=4),
    ]
    for item in invalid:
        with pytest.raises(FoldError):
            fold([*events, item])


def test_pending_action_and_turn_id_cannot_be_reused():
    events = initial_events()
    append(events, "ActionPlayed", played_payload())
    with pytest.raises(FoldError):
        fold([*events, event("ActionPlayed", played_payload(), seq=4)])
    with pytest.raises(FoldError):
        fold([*events, event("TurnStarted", start_payload(1, 1, wire("3"), 0), seq=4)])


@pytest.mark.parametrize("make_events", [landlord_win_events, farmer_win_events])
def test_terminal_boundaries_and_winner_consistency(make_events):
    events = make_events()
    with pytest.raises(FoldError):
        fold([*events, event("TurnStarted", start_payload(100), seq=len(events))])
    with pytest.raises(FoldError):
        fold(
            [
                *events[:-1],
                event("TurnStarted", start_payload(100), seq=len(events) - 1),
            ]
        )
    wrong = "landlord"
    if events[-1].payload.winner_side == "landlord":
        wrong = "farmers"
    with pytest.raises(FoldError):
        fold(
            [
                *events[:-1],
                event("GameFinished", finished_payload(wrong), seq=len(events) - 1),
            ]
        )


@pytest.mark.parametrize(
    "changes", [{"fault_agent": "other"}, {"winner_side": "landlord"}]
)
def test_forfeit_consistent_with_agent_and_side(changes):
    with pytest.raises(FoldError):
        fold(
            [
                *initial_events(),
                event("GameForfeited", {**forfeited_payload(), **changes}, seq=3),
            ]
        )


def test_rules_config_controls_wire_move_validation():
    events = initial_events()
    payload = created_payload()
    payload["rules_config"]["allow_four_with_two"] = False
    events[0] = event("GameCreated", payload)
    append(
        events,
        "ActionPlayed",
        played_payload(text="333344", card_ids=(0, 1, 2, 3, 4, 5)),
    )
    with pytest.raises(FoldError, match="本局规则"):
        fold(events)
    events[0] = event("GameCreated", created_payload())
    assert len(fold(events).played) == 6


def test_rules_config_enables_rocket_kicker_without_changing_core_move():
    hand = (*range(18), 52, 53)
    events = initial_events((hand, tuple(range(18, 35)), tuple(range(35, 52))))
    payload = created_payload()
    payload["rules_config"]["allow_rocket_as_pair_kicker"] = True
    events[0] = event("GameCreated", payload)
    played = played_payload(card_ids=(0, 1, 2, 52, 53))
    played["move"] = {
        "kind": "triple_with_pair",
        "main_rank": 0,
        "length": 1,
        "text": "333XD",
    }
    append(events, "ActionPlayed", played)
    assert len(fold(events).played) == 5
    assert classify(parse("333XD"), RulesConfig()) is None


def test_snapshot_is_frozen_and_every_apply_rechecks_conservation():
    events = initial_events()
    state = fold(events)
    with pytest.raises(FrozenInstanceError):
        state.status = GameStatus.FINISHED
    corrupt = replace(state, played=(0,))
    with pytest.raises(FoldError, match="54"):
        apply(corrupt, event("ActionRejected", rejected_payload(), seq=3))
    assert fold(events) == state


@given(st.permutations(tuple(range(54))))
def test_random_physical_deals_preserve_cards_through_play_and_two_passes(deck):
    hands = (tuple(deck[:20]), tuple(deck[20:37]), tuple(deck[37:]))
    events = initial_events(hands)
    card = hands[0][0]
    text = "3456789TJQKA2XD"[card_id_to_rank(CardId(card))]
    append(events, "ActionPlayed", played_payload(text=text, card_ids=(card,)))
    append_pass(events, 2, 1, text)
    append_pass(events, 3, 2, text)
    state = fold(events)
    assert_conservation(state)
    assert state.played == (card,)
    assert state.hands[0] == hands[0][1:]
    assert state.next_seat == Seat.LANDLORD
    assert state.last_move is None
    assert apply(fold(events[:-1]), events[-1]) == state
