"""T-10 幂等归属/终局锁定/暂停及真实事务失败验收。"""

import json
import sqlite3
from contextlib import closing
from functools import partial

import pytest
from event_fixtures import (
    HANDS,
    event,
    farmer_win_events,
    initial_events,
    landlord_win_events,
)
from game_fixtures import context, database, fault_context

from pkddz.engine.events import Seat
from pkddz.engine.play.game import GameEngine
from pkddz.engine.play.game_context import GameBoundaryError, ToolCall
from pkddz.engine.play.game_store import load_state
from pkddz.engine.state import GameStatus
from pkddz.store import (
    ActionRequest,
    GameRecord,
    append_events,
    create_game,
    open_database,
    read_action_request,
    read_events,
    read_game,
)


@pytest.mark.parametrize("text", ["3", "?", "PASS"])
async def test_reopened_database_replays_without_extra_events_or_revalidation(
    tmp_path, text
):
    path = tmp_path / "game.db"
    with closing(database(path)) as connection:
        game = GameEngine(connection, "game", context)
        original = await game.submit(Seat.LANDLORD, 1, "same", text)
        events = tuple(game.state.events)
        original.response["locally_mutated"] = True
    with closing(open_database(path)) as connection:
        game = GameEngine(connection, "game", context)
        repeated = await game.submit(Seat.LANDLORD, 999, "same", "XD")
        assert repeated.duplicate
        assert "locally_mutated" not in repeated.response
        assert tuple(game.state.events) == events
        assert "duplicate" not in read_action_request(connection, "game", "same")


def _suspended_events(state):
    return [
        event(
            "TurnSuspended",
            {
                "turn_id": state.turn.payload.turn_id,
                "cause": "manual",
                "detail": "hold",
            },
            seq=len(state.events),
        ).model_dump(mode="json")
    ]


@pytest.mark.parametrize("text", ["?", "3"])
async def test_suspend_replays_owner_but_blocks_new_execution_and_cross_seat(
    tmp_path, text
):
    path = tmp_path / "game.db"
    with closing(database(path)) as connection:
        game = GameEngine(connection, "game", context)
        original = await game.submit(Seat.LANDLORD, 1, "old", text)
        append_events(connection, "game", _suspended_events(game.state))
    with closing(open_database(path)) as connection:
        game = GameEngine(connection, "game", context)
        before = game.state
        repeated = await game.submit(Seat.LANDLORD, 999, "old", "?")
        assert repeated.duplicate
        assert repeated.response == original.response
        cross = await game.submit(Seat.FARMER_ONE, 999, "old", "?")
        assert cross.response["reason_code"] == "NOT_YOUR_TURN"
        assert "move" not in cross.response
        with pytest.raises(GameBoundaryError, match="暂停"):
            await game.submit(game.state.next_seat, 1, "new", "3")
        assert read_action_request(connection, "game", "new") is None
        assert game.state == before


@pytest.mark.parametrize("make_events", [landlord_win_events, farmer_win_events])
async def test_last_hand_finished_immediately_and_terminal_replay_is_locked(
    tmp_path, make_events
):
    events = make_events()
    last = events[-2].payload
    path = tmp_path / "game.db"
    with closing(database(path, events[:-2])) as connection:
        game = GameEngine(connection, "game", context)
        accepted = await game.submit(last.seat, last.turn_id, "winner", last.move.text)
        assert accepted.response["game_over"]
        assert game.state.status == GameStatus.FINISHED
        assert [item.type for item in game.state.events[-3:]] == [
            "ToolCalled",
            "ActionPlayed",
            "GameFinished",
        ]
        result = game.state.result
        assert result.payload.scores == events[-1].payload.scores
        assert sum(result.payload.scores) == 0
        assert read_game(connection, "game").status == "FINISHED"
    with closing(open_database(path)) as connection:
        game = GameEngine(connection, "game", context)
        before = game.state
        repeated = await game.submit(last.seat, 0, "winner", "?")
        assert repeated.duplicate
        assert repeated.response == accepted.response
        denied = await game.submit(Seat((last.seat + 1) % 3), 0, "late", "?")
        assert denied.response["reason_code"] == "GAME_OVER"
        assert read_action_request(connection, "game", "late") is None
        assert game.state == before
        with pytest.raises(GameBoundaryError):
            await game.tool_called(
                ToolCall(seat=last.seat, tool="get_rules", args=None, ok=False, ms=0)
            )
        assert game.state.result == result


async def test_second_illegal_replay_after_forfeit_is_not_a_third_penalty(tmp_path):
    with closing(database(tmp_path / "game.db")) as connection:
        game = GameEngine(connection, "game", context)
        await game.submit(Seat.LANDLORD, 1, "bad1", "?")
        second = await game.submit(Seat.LANDLORD, 1, "bad2", "?")
        before = game.state
        repeated = await game.submit(Seat.LANDLORD, 999, "bad2", "3")
        assert repeated.duplicate
        assert repeated.response == second.response
        assert game.state == before
        assert len(read_events(connection, "game")) == 8


async def test_old_cache_without_provable_owner_fails_closed(tmp_path):
    with closing(database(tmp_path / "game.db")) as connection:
        append_events(
            connection,
            "game",
            [],
            request=ActionRequest(
                request_id="legacy", response={"ok": True, "move": {"text": "secret"}}
            ),
        )
        game = GameEngine(connection, "game", context)
        before = game.state
        denied = await game.submit(Seat.LANDLORD, 1, "legacy", "3")
        assert denied.response["reason_code"] == "NOT_YOUR_TURN"
        assert "secret" not in json.dumps(denied.response)
        assert "move" not in denied.response
        assert game.state == before


@pytest.mark.parametrize("cause", ["timeout", "tool_budget", "no_submit"])
async def test_trusted_fault_forfeits_without_play_and_owner_survives_reopen(
    tmp_path, cause
):
    path = tmp_path / "game.db"
    with closing(database(path)) as connection:
        snapshot = partial(fault_context, cause=cause)
        game = GameEngine(connection, "game", snapshot)
        original = await game.submit(Seat.LANDLORD, 1, "fault", "3")
        assert original.response["reason_code"] == "BUDGET_EXHAUSTED"
        assert game.state.result.payload.cause == cause
        assert game.state.result.payload.scores == (-2, 1, 1)
        assert game.state.hands == initial_events()[1].payload.hands
        assert not game.state.history
        assert not game.state.events[-2].payload.ok
    with closing(open_database(path)) as connection:
        game = GameEngine(connection, "game", context)
        replay = await game.submit(Seat.LANDLORD, 999, "fault", "?")
        assert replay.duplicate
        assert replay.response == original.response
        cross = await game.submit(Seat.FARMER_ONE, 1, "fault", "?")
        assert cross.response["reason_code"] == "NOT_YOUR_TURN"


@pytest.mark.parametrize("text", ["3", "?"])
async def test_cache_sql_failure_never_publishes_partial_engine_state(tmp_path, text):
    with closing(database(tmp_path / "game.db")) as connection:
        game = GameEngine(connection, "game", context)
        before = game.state
        connection.execute(
            "CREATE TRIGGER fail_cache BEFORE UPDATE ON games "
            "BEGIN SELECT RAISE(ABORT, 'cache failure'); END"
        )
        with pytest.raises(sqlite3.IntegrityError, match="cache failure"):
            await game.submit(Seat.LANDLORD, 1, "retry", text)
        assert game.state == before
        assert load_state(connection, "game") == before
        assert read_action_request(connection, "game", "retry") is None
        connection.execute("DROP TRIGGER fail_cache")
        response = await game.submit(Seat.LANDLORD, 1, "retry", text)
        assert not response.duplicate
        assert game.state.events[-1].seq >= before.events[-1].seq


async def test_gamefinish_sql_failure_rolls_back_the_winning_play(tmp_path):
    events = landlord_win_events()
    last = events[-2].payload
    with closing(database(tmp_path / "game.db", events[:-2])) as connection:
        game = GameEngine(connection, "game", context)
        before = game.state
        connection.execute(
            "CREATE TRIGGER fail_finish BEFORE INSERT ON events "
            "WHEN NEW.type = 'GameFinished' "
            "BEGIN SELECT RAISE(ABORT, 'finish failure'); END"
        )
        with pytest.raises(sqlite3.IntegrityError, match="finish failure"):
            await game.submit(last.seat, last.turn_id, "winning", last.move.text)
        assert game.state == before
        assert load_state(connection, "game") == before
        assert read_action_request(connection, "game", "winning") is None
        assert all(game.state.hands)


async def test_second_farmer_wins_full_script_with_bombs_and_formal_scores(tmp_path):
    events = initial_events((HANDS[0], HANDS[2], HANDS[1]))
    with closing(database(tmp_path / "game.db", events)) as connection:
        game = GameEngine(connection, "game", context)
        for text in ("3", "PASS", "Q", "PASS", "PASS"):
            await _current_submit(game, text)
        for text in ("8888", "9999", "TTTT"):
            await _bomb_and_pass(game, text)
        accepted = await _current_submit(game, "JJJJ")
        assert accepted.response["game_over"]
        assert game.state.history[-1].payload.seat == Seat.FARMER_TWO
        assert game.state.result.payload.winner_side == "farmers"
        assert game.state.result.payload.scores == (-2, 1, 1)
        assert game.state.result.payload.bombs == 4
        assert game.state.result.payload.anti_spring
        assert not game.state.result.payload.spring
        assert load_state(connection, "game") == game.state


async def _current_submit(game, text):
    turn_id = game.state.turn.payload.turn_id
    return await game.submit(game.state.next_seat, turn_id, f"script-{turn_id}", text)


async def _bomb_and_pass(game, text):
    await _current_submit(game, text)
    await _current_submit(game, "PASS")
    await _current_submit(game, "PASS")


async def test_landlord_one_shot_finishes_with_spring_and_no_future_penalty(tmp_path):
    landlord = tuple(card for card in range(40) if card % 4 < 2)
    remaining = tuple(card for card in range(54) if card not in landlord)
    events = initial_events((landlord, remaining[:17], remaining[17:]))
    with closing(database(tmp_path / "game.db", events)) as connection:
        game = GameEngine(connection, "game", context)
        response = await game.submit(Seat.LANDLORD, 1, "all", "33445566778899TTJJQQ")
        assert response.response["game_over"]
        assert game.state.result.payload.spring
        assert not game.state.result.payload.anti_spring
        assert game.state.result.payload.scores == (2, -1, -1)
        before = game.state
        faulted = GameEngine(
            connection, "game", partial(fault_context, cause="timeout")
        )
        late = await faulted.submit(Seat.LANDLORD, 1, "penalty", "?")
        assert late.response["reason_code"] == "GAME_OVER"
        assert load_state(connection, "game") == before


@pytest.mark.parametrize("cause", ["timeout", "tool_budget", "no_submit"])
async def test_current_query_can_record_trusted_forfeit_without_illegal_attempt(
    tmp_path, cause
):
    with closing(database(tmp_path / "game.db")) as connection:
        game = GameEngine(connection, "game", partial(fault_context, cause=cause))
        await game.tool_called(
            ToolCall(seat=Seat.LANDLORD, tool="get_rules", args=None, ok=False, ms=1)
        )
        assert game.state.result.payload.cause == cause
        assert game.state.status == GameStatus.FORFEITED
        assert not any(item.type == "ActionRejected" for item in game.state.events)


async def test_noncurrent_query_cannot_forfeit_current_player(tmp_path):
    with closing(database(tmp_path / "game.db")) as connection:
        game = GameEngine(
            connection, "game", partial(fault_context, cause="tool_budget")
        )
        before = game.state
        with pytest.raises(GameBoundaryError, match="非本回合查询"):
            await game.tool_called(
                ToolCall(
                    seat=Seat.FARMER_ONE, tool="get_rules", args=None, ok=False, ms=1
                )
            )
        assert load_state(connection, "game") == before


async def test_same_request_id_is_scoped_to_game_and_cross_seat_stays_private(tmp_path):
    with closing(database(tmp_path / "game.db")) as connection:
        create_game(
            connection,
            GameRecord(
                id="other",
                track_id="track",
                deal_id="deal",
                perm_idx=0,
                seat_map={"0": "agent0", "1": "agent1", "2": "agent2"},
            ),
        )
        other_events = [
            item.model_copy(update={"game_id": "other"}) for item in initial_events()
        ]
        append_events(
            connection, "other", [item.model_dump(mode="json") for item in other_events]
        )
        first = GameEngine(connection, "game", context)
        second = GameEngine(connection, "other", context)
        one = await first.submit(Seat.LANDLORD, 1, "same", "3")
        two = await second.submit(Seat.LANDLORD, 1, "same", "4")
        assert one.response["move"]["text"] == "3"
        assert two.response["move"]["text"] == "4"
        assert not one.duplicate and not two.duplicate
        assert first.state.created.game_id != second.state.created.game_id


def _next_turn_failure(state):
    if not state.turn_open:
        raise OSError("trusted boundary unavailable")
    return context(state)


async def test_trusted_boundary_failure_is_not_an_illegal_action_or_partial_play(
    tmp_path,
):
    with closing(database(tmp_path / "game.db")) as connection:
        game = GameEngine(connection, "game", _next_turn_failure)
        before = game.state
        with pytest.raises(OSError, match="trusted boundary unavailable"):
            await game.submit(Seat.LANDLORD, 1, "retry", "3")
        assert game.state == before
        assert load_state(connection, "game") == before
        assert read_action_request(connection, "game", "retry") is None
        retry = GameEngine(connection, "game", context)
        accepted = await retry.submit(Seat.LANDLORD, 1, "retry", "3")
        assert accepted.response["ok"]
        assert not accepted.duplicate
