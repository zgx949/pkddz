"""T-10 完整提交路径：五类原因、预检、纠正、真实 fold/SQLite 和正式分。"""

import asyncio
import json
from contextlib import closing

import pytest
from event_fixtures import initial_events
from game_fixtures import context, database

from pkddz.engine.events import ActionPlayed, ActionRejected, Seat, ToolCalled
from pkddz.engine.observation import build_observation
from pkddz.engine.play.game import GameEngine
from pkddz.engine.play.game_context import GameBoundaryError, Presentation, ToolCall
from pkddz.engine.play.game_store import load_state
from pkddz.engine.state import GameStatus, fold
from pkddz.store import read_action_request, read_events


@pytest.fixture
def engine(tmp_path):
    with closing(database(tmp_path / "engine.db")) as connection:
        yield GameEngine(connection, "game", context)


async def test_start_opens_only_first_turn_and_recovers_existing_open_turn(tmp_path):
    with closing(database(tmp_path / "game.db", initial_events()[:2])) as connection:
        game = GameEngine(connection, "game", context)
        state = await game.start()
        assert state.turn.payload.turn_id == 1
        assert state.turn.payload.lead
        assert state.turn.payload.seat == Seat.LANDLORD
        assert await game.start() == state
        assert load_state(connection, "game") == state


async def test_valid_submission_records_one_tool_one_play_and_next_turn(engine):
    before = engine.state
    result = await engine.submit(Seat.LANDLORD, 1, "first", "3")
    assert result.response == {
        "ok": True,
        "move": {"kind": "single", "main_rank": 0, "length": 1, "text": "3"},
        "game_over": False,
    }
    assert not result.duplicate
    assert tuple(item.type for item in engine.state.events[-3:]) == (
        "ToolCalled",
        "ActionPlayed",
        "TurnStarted",
    )
    assert engine.state.hands[0] == before.hands[0][1:]
    assert engine.state.hands[1:] == before.hands[1:]
    assert engine.state.turn.payload.turn_id == 2
    assert engine.state.turn.payload.seat == Seat.FARMER_ONE
    assert fold(engine.state.events) == engine.state
    assert isinstance(engine.state.events[-2], ActionPlayed)
    tool = engine.state.events[-3]
    assert tool.payload.ok
    assert "seat" not in tool.payload.args


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("?", "PARSE_ERROR"),
        ("XD", "NOT_IN_HAND"),
        ("34", "INVALID_PATTERN"),
        ("PASS", "MUST_PLAY"),
    ],
)
async def test_first_rule_error_keeps_hand_and_allows_one_correction(
    engine, text, code
):
    before = engine.state
    result = await engine.submit(Seat.LANDLORD, 1, "bad", text)
    assert result.response["reason_code"] == code
    assert result.response["attempts_left"] == 1
    assert engine.state.hands == before.hands
    assert engine.state.turn == before.turn
    assert engine.state.turn_open
    assert isinstance(engine.state.events[-1], ActionRejected)
    assert [item.type for item in engine.state.events[-2:]] == [
        "ToolCalled",
        "ActionRejected",
    ]
    corrected = await engine.submit(Seat.LANDLORD, 1, "good", "3")
    assert corrected.response["ok"]
    assert len(engine.state.history) == 1
    assert engine.state.status == GameStatus.PLAYING


async def test_cannot_beat_is_not_missing_cards_and_second_invalid_forfeits(engine):
    await engine.submit(Seat.LANDLORD, 1, "lead", "7777")
    result = await engine.submit(Seat.FARMER_ONE, 2, "weak", "8")
    assert result.response["reason_code"] == "CANNOT_BEAT"
    result = await engine.submit(Seat.FARMER_ONE, 2, "weak-again", "8")
    assert result.response["attempts_left"] == 0
    assert engine.state.status == GameStatus.FORFEITED
    assert engine.state.result.payload.fault_agent == "agent1"
    assert engine.state.result.payload.cause == "illegal_twice"
    assert engine.state.result.payload.scores == (2, -1, -1)
    assert sum(engine.state.result.payload.scores) == 0
    assert len(engine.state.history) == 1


@pytest.mark.parametrize("seat", [Seat.LANDLORD, Seat.FARMER_ONE, Seat.FARMER_TWO])
async def test_both_sides_are_penalized_with_formal_zero_sum_scores(engine, seat):
    await _advance_to(engine, seat)
    turn_id = engine.state.turn.payload.turn_id
    await engine.submit(seat, turn_id, "bad1", "?")
    before = engine.state.hands
    await engine.submit(seat, turn_id, "bad2", "?")
    payload = engine.state.result.payload
    assert payload.fault_seat == seat
    assert payload.fault_agent == f"agent{int(seat)}"
    assert sum(payload.scores) == 0
    expected = (2, -1, -1)
    if seat == Seat.LANDLORD:
        expected = (-2, 1, 1)
    assert payload.scores == expected
    assert engine.state.hands == before


async def _advance_to(game, seat):
    if seat != Seat.LANDLORD:
        await game.submit(Seat.LANDLORD, 1, "lead", "3")
    if seat == Seat.FARMER_TWO:
        await game.submit(Seat.FARMER_ONE, 2, "pass", "PASS")


async def test_two_passes_reset_lead_and_correction_chance(engine):
    await engine.submit(Seat.LANDLORD, 1, "lead", "3")
    await engine.submit(Seat.FARMER_ONE, 2, "p1", "PASS")
    await engine.submit(Seat.FARMER_TWO, 3, "p2", "PASS")
    assert engine.state.turn.payload.lead
    assert engine.state.next_seat == Seat.LANDLORD
    rejected = await engine.submit(Seat.LANDLORD, 4, "bad-pass", "PASS")
    assert rejected.response["reason_code"] == "MUST_PLAY"
    assert rejected.response["attempts_left"] == 1


@pytest.mark.parametrize(
    ("seat", "turn_id", "code"),
    [
        (Seat.FARMER_ONE, 0, "STALE_TURN"),
        (Seat.LANDLORD, 0, "STALE_TURN"),
        (Seat.FARMER_ONE, 1, "NOT_YOUR_TURN"),
        (Seat.FARMER_TWO, 1, "NOT_YOUR_TURN"),
    ],
)
async def test_preflight_order_and_no_events_no_cached_result(
    engine, seat, turn_id, code
):
    before = engine.state
    result = await engine.submit(seat, turn_id, "preflight", "?")
    assert result.response["reason_code"] == code
    assert not result.duplicate
    assert engine.state == before
    await engine.submit(Seat.LANDLORD, 1, "bad", "?")
    assert engine.state.events[-1].payload.attempts_left == 1


async def test_not_in_hand_precedes_pattern_and_parse_precedes_hand(engine):
    missing = await engine.submit(Seat.LANDLORD, 1, "missing", "3D")
    assert missing.response["reason_code"] == "NOT_IN_HAND"
    invalid = await engine.submit(Seat.LANDLORD, 1, "parse", "DD")
    assert invalid.response["reason_code"] == "PARSE_ERROR"


@pytest.mark.parametrize("text", ["3", "?", "PASS"])
async def test_concurrent_same_request_executes_once(engine, text):
    before = len(engine.state.events)
    results = await asyncio.gather(*_same_requests(engine, text))
    assert sum(not item.duplicate for item in results) == 1
    assert all(item.response == results[0].response for item in results)
    difference = len(engine.state.events) - before
    expected = 2
    if text == "3":
        expected = 3
    assert difference == expected


def _same_requests(game, text):
    return [game.submit(Seat.LANDLORD, 1, "same", text) for _ in range(12)]


async def test_cross_seat_collision_does_not_reveal_original_move(engine):
    original = await engine.submit(Seat.LANDLORD, 1, "secret", "3333")
    before = engine.state
    for seat in (Seat.FARMER_ONE, Seat.FARMER_TWO):
        result = await engine.submit(seat, 999, "secret", "XD")
        assert result.response["reason_code"] == "NOT_YOUR_TURN"
        assert "move" not in result.response
        assert "3333" not in json.dumps(result.response)
        assert not result.duplicate
    assert engine.state == before
    repeated = await engine.submit(Seat.LANDLORD, 999, "secret", "?")
    assert repeated.response == original.response
    assert repeated.duplicate


async def test_presentation_truncated_and_never_in_player_observation(engine):
    presentation = Presentation(taunt="说" * 50, emotion="smug", reason="想" * 60)
    await engine.submit(Seat.LANDLORD, 1, "p", "3", presentation=presentation)
    played = engine.state.history[-1]
    assert played.payload.taunt == "说" * 30
    assert played.payload.reason == "想" * 40
    assert played.payload.emotion == "smug"
    for seat in Seat:
        observed = build_observation(
            engine.state, seat, budget=context(engine.state).budget
        )
        serialized = json.dumps(observed, ensure_ascii=False)
        assert "说" not in serialized
        assert "想" not in serialized
        assert "smug" not in serialized


async def test_query_facts_include_failures_and_allow_out_of_turn_seat(engine):
    before = engine.state.hands
    await engine.tool_called(
        ToolCall(
            seat=Seat.FARMER_ONE, tool="get_observation", args=None, ok=False, ms=7
        )
    )
    tool = engine.state.events[-1]
    assert isinstance(tool, ToolCalled)
    assert not tool.payload.ok
    assert tool.payload.seat == Seat.FARMER_ONE
    assert tool.payload.ms == 7
    assert engine.state.hands == before
    assert engine.state.turn_open


async def test_untrusted_seat_and_duplicate_tool_logging_are_boundary_errors(engine):
    with pytest.raises(GameBoundaryError, match="可信"):
        await engine.submit(0, 1, "untrusted", "3")
    with pytest.raises(GameBoundaryError, match="submit"):
        await engine.tool_called(
            ToolCall(seat=Seat.LANDLORD, tool="submit_action", args=None, ok=True, ms=0)
        )


async def test_preflight_results_not_cached_in_sql(tmp_path):
    with closing(database(tmp_path / "game.db")) as connection:
        game = GameEngine(connection, "game", context)
        await game.submit(Seat.LANDLORD, 0, "later", "?")
        assert read_action_request(connection, "game", "later") is None
        accepted = await game.submit(Seat.LANDLORD, 1, "later", "3")
        assert accepted.response["ok"]
        assert len(read_events(connection, "game")) == 6


@pytest.mark.parametrize("seat", [Seat.LANDLORD, Seat.FARMER_ONE, Seat.FARMER_TWO])
async def test_missing_opponent_rank_does_not_search_other_hands(engine, seat):
    await _advance_to(engine, seat)
    text = "X"
    if seat == Seat.FARMER_TWO:
        text = "3"
    before = engine.state.hands
    result = await engine.submit(
        seat, engine.state.turn.payload.turn_id, "foreign", text
    )
    assert result.response["reason_code"] == "NOT_IN_HAND"
    assert engine.state.hands == before
    assert "card_ids" not in result.response


async def test_rejection_replay_preserves_correction_and_different_raw_text(engine):
    first = await engine.submit(Seat.LANDLORD, 1, "bad", "?")
    before = engine.state
    repeated = await engine.submit(Seat.LANDLORD, 1, "bad", "3")
    assert repeated.duplicate
    assert repeated.response == first.response
    assert engine.state == before
    accepted = await engine.submit(Seat.LANDLORD, 1, "corrected", "3")
    assert accepted.response["ok"]
