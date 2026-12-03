"""T-10 真实规则、fold 与临时 SQLite 集成；不模拟前置模块。"""

import sqlite3
from contextlib import closing

import pytest
from event_fixtures import (
    HANDS,
    event,
    farmer_win_events,
    initial_events,
    landlord_win_events,
    played_payload,
)

from pkddz.core import PatternKind, RulesConfig, legal_moves, parse
from pkddz.engine.play.game_rules import (
    IllegalActionError,
    check_follow,
    choose_cards,
    classify_action,
    finished_payload,
    hand_counts,
    parse_action,
    rules_for,
    wire_move,
)
from pkddz.engine.play.game_store import load_state, persist
from pkddz.engine.state import FoldError, fold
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


def _database(path, events):
    connection = open_database(path)
    create_game(
        connection,
        GameRecord(
            id="game",
            track_id="track",
            deal_id="deal",
            perm_idx=0,
            seat_map={"0": "agent0", "1": "agent1", "2": "agent2"},
        ),
    )
    append_events(connection, "game", [item.model_dump(mode="json") for item in events])
    return connection


@pytest.mark.parametrize("text", ["", "1 0", "33333", "B,J", "PASS3", "?"])
def test_parse_errors_are_player_faults_without_private_details(text):
    with pytest.raises(IllegalActionError) as caught:
        parse_action(text)
    assert caught.value.code == "PARSE_ERROR"
    assert str(caught.value) == "牌面无法解析"


@pytest.mark.parametrize("text", ["3，3", "10BJRJ", "过", "不出", "pass"])
def test_parser_reuses_frozen_aliases(text):
    assert parse_action(text) == parse(text)


@pytest.mark.parametrize("seat", [0, 1, 2])
def test_selection_only_uses_this_seat_and_is_deterministic(seat):
    hand = HANDS[seat]
    counts = hand_counts(hand)
    assert choose_cards(tuple(reversed(hand)), counts) == hand
    assert choose_cards(hand, parse("PASS")) == ()
    other = HANDS[(seat + 1) % 3]
    with pytest.raises(IllegalActionError) as caught:
        choose_cards(hand, hand_counts(other))
    assert caught.value.code == "NOT_IN_HAND"
    assert str(caught.value) == "手里没有这些牌"


@pytest.mark.parametrize("text", ["34", "3344", "3456"])
def test_invalid_pattern_is_attributable(text):
    with pytest.raises(IllegalActionError) as caught:
        classify_action(parse(text), RulesConfig())
    assert caught.value.code == "INVALID_PATTERN"


@pytest.mark.parametrize(
    ("text", "previous", "code"),
    [("PASS", None, "MUST_PLAY"), ("33", "44", "CANNOT_BEAT")],
)
def test_follow_errors_have_frozen_reasons(text, previous, code):
    move = classify_action(parse(text), RulesConfig())
    prev_move = None
    if previous is not None:
        prev_move = classify_action(parse(previous), RulesConfig())
    with pytest.raises(IllegalActionError) as caught:
        check_follow(move, prev_move)
    assert caught.value.code == code


@pytest.mark.parametrize(
    ("text", "previous"), [("3", None), ("PASS", "33"), ("44", "33"), ("XD", "2222")]
)
def test_legal_follow_and_wire_reuse_core(text, previous):
    move = classify_action(parse(text), RulesConfig())
    prev_move = None
    if previous is not None:
        prev_move = classify_action(parse(previous), RulesConfig())
    check_follow(move, prev_move)
    assert wire_move(move).model_dump(mode="json") == {
        "kind": move.kind.value,
        "main_rank": move.main_rank,
        "length": move.length,
        "text": move.text,
    }


def test_rules_come_from_game_snapshot():
    state = fold(initial_events())
    assert rules_for(state) == RulesConfig()


def test_game_rule_switch_is_used_instead_of_global_default():
    events = initial_events()
    raw = events[0].payload.model_dump(mode="json")
    raw["rules_config"]["allow_four_with_two"] = False
    events[0] = event("GameCreated", raw)
    rules = rules_for(fold(events))
    assert not rules.allow_four_with_two
    with pytest.raises(IllegalActionError) as caught:
        classify_action(parse("333345"), rules)
    assert caught.value.code == "INVALID_PATTERN"
    assert classify_action(parse("333345"), RulesConfig()).kind == (
        PatternKind.FOUR_WITH_TWO_SINGLES
    )


@pytest.mark.parametrize("seat", [0, 1, 2])
@pytest.mark.parametrize("previous", [None, "33", "XD"])
def test_generated_actions_pass_real_individual_validators(seat, previous):
    previous_move = None
    if previous is not None:
        previous_move = classify_action(parse(previous), RulesConfig())
    hand = HANDS[seat]
    moves = legal_moves(hand_counts(hand), previous_move, RulesConfig())
    for move in moves:
        _assert_generated_action(hand, move, previous_move)


def _assert_generated_action(hand, move, previous):
    counts = parse_action(move.text)
    chosen = choose_cards(hand, counts)
    assert set(chosen) <= set(hand)
    assert hand_counts(chosen) == counts
    assert classify_action(counts, RulesConfig()) == move
    check_follow(move, previous)


@pytest.mark.parametrize("make_events", [landlord_win_events, farmer_win_events])
def test_normal_finish_uses_formal_scores_and_real_play_statistics(make_events):
    state = fold(make_events()[:-1])
    result = finished_payload(state)
    assert result.winner_side == make_events()[-1].payload.winner_side
    assert result.scores == make_events()[-1].payload.scores
    assert sum(result.scores) == 0
    assert result.bombs == sum(
        item.payload.move.kind == PatternKind.BOMB for item in state.history
    )
    assert result.rockets == sum(
        item.payload.move.kind == PatternKind.ROCKET for item in state.history
    )
    assert result.spring == (result.winner_side == "landlord")
    assert result.anti_spring == (result.winner_side == "farmers")


def test_cannot_finish_before_anyone_empties_hand():
    with pytest.raises(ValueError, match="尚无人出完"):
        finished_payload(fold(initial_events()))


def _played(state):
    return event("ActionPlayed", played_payload(), seq=len(state.events))


def test_persist_atomically_saves_response_events_and_replays_after_reopen(tmp_path):
    path = tmp_path / "game.db"
    with closing(_database(path, initial_events())) as connection:
        state = load_state(connection, "game")
        request = ActionRequest(request_id="request-1", response={"ok": True})
        updated = persist(connection, state, [_played(state)], request=request)
        assert len(state.hands[0]) == 20
        assert len(updated.hands[0]) == 19
        assert read_action_request(connection, "game", "request-1") == {"ok": True}
        assert read_game(connection, "game").status == "PLAYING"
    with closing(open_database(path)) as connection:
        assert load_state(connection, "game") == updated


def test_duplicate_sql_request_rolls_back_entire_event_batch(tmp_path):
    with closing(_database(tmp_path / "game.db", initial_events())) as connection:
        state = load_state(connection, "game")
        request = ActionRequest(request_id="same", response={"ok": False})
        append_events(connection, "game", [], request=request)
        with pytest.raises(sqlite3.IntegrityError):
            persist(connection, state, [_played(state)], request=request)
        assert load_state(connection, "game") == state
        assert read_action_request(connection, "game", "same") == {"ok": False}


def test_cache_write_failure_rolls_back_events_and_idempotency(tmp_path):
    with closing(_database(tmp_path / "game.db", initial_events())) as connection:
        state = load_state(connection, "game")
        connection.execute(
            "CREATE TRIGGER fail_cache BEFORE UPDATE ON games "
            "BEGIN SELECT RAISE(ABORT, 'injected disk boundary failure'); END"
        )
        request = ActionRequest(request_id="new", response={"ok": True})
        with pytest.raises(sqlite3.IntegrityError, match="disk boundary"):
            persist(connection, state, [_played(state)], request=request)
        assert load_state(connection, "game") == state
        assert read_action_request(connection, "game", "new") is None
        assert read_game(connection, "game").status == "CREATED"


def test_invalid_fold_never_reaches_sql(tmp_path):
    with closing(_database(tmp_path / "game.db", initial_events())) as connection:
        state = load_state(connection, "game")
        invalid = event("ActionPlayed", played_payload(card_ids=(20,)), seq=3)
        with pytest.raises(FoldError):
            persist(connection, state, [invalid])
        assert len(read_events(connection, "game")) == 3
        assert load_state(connection, "game") == state


@pytest.mark.parametrize("make_events", [landlord_win_events, farmer_win_events])
def test_last_play_and_formal_finish_are_one_atomic_batch(tmp_path, make_events):
    events = make_events()
    prefix = events[:-2]
    before_finish = fold(events[:-1])
    final = event(
        "GameFinished",
        finished_payload(before_finish).model_dump(),
        seq=len(events) - 1,
    )
    path = tmp_path / "game.db"
    with closing(_database(path, prefix)) as connection:
        state = load_state(connection, "game")
        updated = persist(connection, state, [events[-2], final])
        assert updated.result == final
        cached = read_game(connection, "game")
        assert cached.status == "FINISHED"
        assert cached.result["scores"] == list(final.payload.scores)
        assert load_state(connection, "game") == updated


def test_finish_insert_failure_leaves_last_hand_and_response_uncommitted(tmp_path):
    events = landlord_win_events()
    with closing(_database(tmp_path / "game.db", events[:-2])) as connection:
        state = load_state(connection, "game")
        connection.execute(
            "CREATE TRIGGER fail_finish BEFORE INSERT ON events "
            "WHEN NEW.type = 'GameFinished' "
            "BEGIN SELECT RAISE(ABORT, 'finish storage failure'); END"
        )
        request = ActionRequest(request_id="last", response={"ok": True})
        with pytest.raises(sqlite3.IntegrityError, match="finish storage"):
            persist(connection, state, events[-2:], request=request)
        assert all(load_state(connection, "game").hands)
        assert load_state(connection, "game") == state
        assert read_action_request(connection, "game", "last") is None
