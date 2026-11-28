"""FR-RULE-09：最后一手锁定正常胜方，后续只记录一致的 GameFinished。"""

import pytest
from event_fixtures import (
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
    landlord_win_events,
    played_payload,
    rejected_payload,
    start_payload,
    wire,
)

from pkddz.core import CardId, card_id_to_rank
from pkddz.engine.state import FoldError, GameStatus, apply, fold


def _one_shot_landlord_events():
    hand = tuple(card for card in range(40) if card % 4 < 2)
    remaining = tuple(card for card in range(54) if card not in hand)
    events = initial_events((hand, remaining[:17], remaining[17:]))
    append(
        events,
        "ActionPlayed",
        played_payload(text="33445566778899TTJJQQ", card_ids=hand),
    )
    payload = {**finished_payload(), "bombs": 0}
    append(events, "GameFinished", payload)
    return events


def _second_farmer_bomb(events, rank):
    turn_id = rank * 3 + 6
    bomb = "89TJ"[rank] * 4
    append(events, "TurnStarted", start_payload(turn_id, 2))
    append(
        events,
        "ActionPlayed",
        played_payload(turn_id, 2, bomb, tuple(range(20 + rank * 4, 24 + rank * 4))),
    )
    if rank < 3:
        append_pass(events, turn_id + 1, 0, bomb, 2)
        append_pass(events, turn_id + 2, 1, bomb, 2)


def _second_farmer_win_events():
    events = initial_events((HANDS[0], HANDS[2], HANDS[1]))
    append(events, "ActionPlayed", played_payload())
    append_pass(events, 2, 1, "3")
    append(events, "TurnStarted", start_payload(3, 2, wire("3"), 0))
    append(events, "ActionPlayed", played_payload(3, 2, "Q", (36,)))
    append_pass(events, 4, 0, "Q", 2)
    append_pass(events, 5, 1, "Q", 2)
    for rank in range(4):
        _second_farmer_bomb(events, rank)
    payload = finished_payload("farmers")
    payload.update(scores=(-2, 1, 1), bombs=4, spring=False)
    append(events, "GameFinished", payload)
    return events


_WINNING_SEQUENCES = [
    pytest.param(_one_shot_landlord_events, id="landlord-one-shot-ten-pairs"),
    pytest.param(landlord_win_events, id="landlord-multiple-plays"),
    pytest.param(farmer_win_events, id="farmer-seat-one"),
    pytest.param(_second_farmer_win_events, id="farmer-seat-two"),
]


@pytest.mark.parametrize("make_events", _WINNING_SEQUENCES)
@pytest.mark.parametrize("fault_seat", [0, 1, 2])
@pytest.mark.parametrize(
    "cause", ["illegal_twice", "timeout", "tool_budget", "no_submit"]
)
def test_exhausted_hand_cannot_be_forfeited(make_events, fault_seat, cause):
    events = make_events()[:-1]
    state = fold(events)
    assert any(not hand for hand in state.hands)
    payload = {**forfeited_payload(fault_seat), "cause": cause}
    invalid = event("GameForfeited", payload, seq=len(events))
    with pytest.raises(FoldError, match="出完牌"):
        apply(state, invalid)
    with pytest.raises(FoldError, match="出完牌"):
        fold([*events, invalid])
    assert fold(events) == state
    assert_conservation(state)


def _post_win_events(state):
    turn_id = state.turn.payload.turn_id + 1
    seat = state.next_seat
    card_id = state.hands[seat][0]
    text = "3456789TJQKA2XD"[card_id_to_rank(CardId(card_id))]
    return [
        ("GameCreated", created_payload()),
        ("Dealt", dealt_payload()),
        (
            "TurnStarted",
            start_payload(turn_id, seat, state.last_move, state.last_seat),
        ),
        ("ActionPlayed", played_payload(turn_id, seat, text, (card_id,))),
        (
            "ToolCalled",
            {
                "turn_id": turn_id,
                "seat": seat,
                "tool": "get_rules",
                "args": {},
                "ok": True,
                "ms": 1,
            },
        ),
        ("ActionRejected", rejected_payload()),
        ("TurnSuspended", {"turn_id": turn_id, "cause": "manual", "detail": ""}),
        ("TurnResumed", {"turn_id": turn_id}),
    ]


@pytest.mark.parametrize("make_events", _WINNING_SEQUENCES)
def test_exhausted_hand_rejects_new_turns_plays_and_other_nonfinish_events(make_events):
    events = make_events()[:-1]
    state = fold(events)
    for kind, payload in _post_win_events(state):
        invalid = event(kind, payload, seq=len(events))
        with pytest.raises(FoldError):
            apply(state, invalid)
        with pytest.raises(FoldError):
            fold([*events, invalid])
    assert fold(events) == state


@pytest.mark.parametrize("make_events", _WINNING_SEQUENCES)
def test_exhausted_hand_accepts_matching_finish_with_scores_and_statistics(make_events):
    events = make_events()
    prefix = fold(events[:-1])
    finished = apply(prefix, events[-1])
    assert finished == fold(events)
    assert finished.status == GameStatus.FINISHED
    assert finished.result is events[-1]
    assert finished.result.payload.model_dump() == events[-1].payload.model_dump()
    official_scores = {"landlord": (2, -1, -1), "farmers": (-2, 1, 1)}
    assert (
        finished.result.payload.scores
        == official_scores[finished.result.payload.winner_side]
    )
    assert finished.hands is prefix.hands
    assert finished.played is prefix.played
    assert finished.history is prefix.history
    assert prefix.result is None
    assert_conservation(finished)


@pytest.mark.parametrize("make_events", _WINNING_SEQUENCES)
def test_exhausted_hand_rejects_finish_for_opposite_side(make_events):
    events = make_events()
    payload = events[-1].payload.model_dump()
    winner = "landlord"
    if payload["winner_side"] == "landlord":
        winner = "farmers"
    invalid = event(
        "GameFinished", {**payload, "winner_side": winner}, seq=len(events) - 1
    )
    with pytest.raises(FoldError):
        apply(fold(events[:-1]), invalid)
    with pytest.raises(FoldError):
        fold([*events[:-1], invalid])


@pytest.mark.parametrize("fault_seat", [0, 1, 2])
def test_midgame_forfeit_remains_valid_after_an_accepted_play(fault_seat):
    events = initial_events()
    append(events, "ActionPlayed", played_payload())
    append(events, "TurnStarted", start_payload(2, 1, wire("3"), 0))
    before = fold(events)
    assert all(before.hands)
    payload = forfeited_payload(fault_seat)
    finish = event("GameForfeited", payload, seq=len(events))
    state = apply(before, finish)
    assert state == fold([*events, finish])
    assert state.status == GameStatus.FORFEITED
    assert state.result is finish
    assert state.result.payload.scores == tuple(payload["scores"])
    assert state.result.payload.winner_side == payload["winner_side"]
    assert_conservation(state)
