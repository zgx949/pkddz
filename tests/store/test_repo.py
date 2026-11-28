import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import TypeAdapter
from store_fixtures import (
    event,
    finished_events,
    forfeited_events,
    game,
    initial_events,
    tool_event,
)

from pkddz.engine import Event, GameStatus, fold
from pkddz.store import (
    ActionRequest,
    StoreError,
    append_events,
    create_game,
    open_database,
    read_action_request,
    read_events,
    transaction,
)

EVENTS = TypeAdapter(Event)


def test_atomic_events_and_request_survive_reopen(database, tmp_path):
    events = forfeited_events()
    response = {"ok": False, "reason_code": "MUST_PLAY", "attempts_left": 1}
    append_events(
        database,
        "g",
        events,
        request=ActionRequest(
            request_id="r",
            response=response,
        ),
    )
    database.close()
    reopened = open_database(tmp_path / "store.sqlite")
    try:
        assert read_events(reopened, "g") == events
        assert read_action_request(reopened, "g", "r") == response
        assert read_events(reopened, "g", from_seq=5) == events[5:]
        assert read_events(reopened, "g", from_seq=100) == []
        state = fold(
            [EVENTS.validate_python(raw) for raw in read_events(reopened, "g")]
        )
        assert state.status == GameStatus.FORFEITED
        assert state.result.payload.scores == (-2, 1, 1)
    finally:
        reopened.close()


def test_normal_game_recovers_exact_state_from_disk(database, tmp_path):
    events = finished_events()
    expected = fold([EVENTS.validate_python(raw) for raw in events])
    midpoint = len(events) // 2
    append_events(database, "g", events[:midpoint])
    database.close()
    reopened = open_database(tmp_path / "store.sqlite")
    try:
        prefix = read_events(reopened, "g")
        assert fold([EVENTS.validate_python(raw) for raw in prefix]).status == "PLAYING"
        append_events(reopened, "g", events[midpoint:])
        recovered = fold(
            [EVENTS.validate_python(raw) for raw in read_events(reopened, "g")]
        )
        assert recovered == expected
        assert recovered.status == "FINISHED"
        assert recovered.hands[0] == ()
        assert len(recovered.played) == 20
        assert recovered.result.payload.scores == (2, -1, -1)
    finally:
        reopened.close()


def test_mid_transaction_failure_leaves_neither_events_nor_request(database, tmp_path):
    database.execute("""CREATE TRIGGER fail_request BEFORE INSERT ON action_requests
        BEGIN SELECT RAISE(ABORT, 'synthetic disk failure'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="synthetic disk failure"):
        append_events(
            database,
            "g",
            [event()],
            request=ActionRequest(
                request_id="r",
                response={"ok": True},
            ),
        )
    database.close()
    reopened = open_database(tmp_path / "store.sqlite")
    try:
        assert read_events(reopened, "g") == []
        assert read_action_request(reopened, "g", "r") is None
    finally:
        reopened.close()


def test_duplicate_request_preserves_first_result_and_rolls_back_new_event(database):
    first = ActionRequest(request_id="same", response={"ok": True})
    append_events(database, "g", [event()], request=first)
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        append_events(
            database,
            "g",
            [event(seq=1)],
            request=ActionRequest(
                request_id="same",
                response={"ok": False},
            ),
        )
    assert read_events(database, "g") == [event()]
    assert read_action_request(database, "g", "same") == {"ok": True}


@pytest.mark.parametrize("seq", [0, 2, 10], ids=["duplicate", "gap", "large-gap"])
def test_sequence_conflict_is_explicit_and_atomic(database, seq):
    append_events(database, "g", [event()])
    with pytest.raises(StoreError, match="seq"):
        append_events(database, "g", [event(seq=seq)])
    assert read_events(database, "g") == [event()]


@pytest.mark.parametrize("invalid", ["cross-game", "gap", "reverse"])
def test_invalid_batch_rolls_back_earlier_inserts(database, invalid):
    bad = event(seq=2)
    if invalid == "cross-game":
        bad = event(seq=1, game_id="other")
    if invalid == "reverse":
        bad = event(seq=0)
    with pytest.raises(StoreError):
        append_events(
            database,
            "g",
            [event(), bad],
            request=ActionRequest(
                request_id="r",
                response={},
            ),
        )
    assert read_events(database, "g") == []
    assert read_action_request(database, "g", "r") is None


def test_game_scopes_sequence_and_request_keys(database):
    create_game(database, game("other"))
    first = ActionRequest(request_id="same", response={"game": "g"})
    second = ActionRequest(request_id="same", response={"game": "other"})
    append_events(database, "g", [event()], request=first)
    append_events(database, "other", [event(game_id="other")], request=second)
    assert read_action_request(database, "g", "same") == {"game": "g"}
    assert read_action_request(database, "other", "same") == {"game": "other"}
    assert read_events(database, "other") == [event(game_id="other")]
    assert read_action_request(database, "missing", "same") is None
    assert read_events(database, "missing") == []


def test_unknown_game_and_negative_cursor_rejected(database):
    with pytest.raises(StoreError, match="不存在"):
        append_events(database, "unknown", [event(game_id="unknown")])
    with pytest.raises(StoreError, match="负数"):
        read_events(database, "g", from_seq=-1)


@pytest.mark.parametrize(
    "statement", ["UPDATE events SET seq = 9", "DELETE FROM events"]
)
def test_database_itself_rejects_event_mutation(database, statement):
    append_events(database, "g", [event()])
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        database.execute(statement)
    database.rollback()
    assert read_events(database, "g") == [event()]


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT OR REPLACE INTO events SELECT game_id, seq, type, ?, ts, game_clock_ms "
        "FROM events WHERE game_id='g' AND seq=0",
        "REPLACE INTO events SELECT game_id, seq, type, ?, ts, game_clock_ms "
        "FROM events WHERE game_id='g' AND seq=0",
    ],
)
def test_replace_cannot_rewrite_existing_events_or_leave_partial_batch(
    database,
    tmp_path,
    statement,
):
    prefix = initial_events()
    append_events(database, "g", prefix)
    with (
        pytest.raises(sqlite3.IntegrityError, match="append-only"),
        transaction(database),
    ):
        append_events(database, "g", [tool_event()])
        database.execute(statement, ('{"prompt_version":"rewritten-history"}',))
    assert read_events(database, "g") == prefix
    database.close()
    reopened = open_database(tmp_path / "store.sqlite")
    try:
        assert reopened.execute("PRAGMA recursive_triggers").fetchone()[0] == 1
        assert read_events(reopened, "g") == prefix
        append_events(reopened, "g", [tool_event()])
        assert read_events(reopened, "g") == [*prefix, tool_event()]
    finally:
        reopened.close()


@given(st.lists(st.integers(min_value=0, max_value=10000), max_size=15))
@settings(max_examples=25, deadline=None)
def test_arbitrary_payloads_persist_order_and_are_detached(numbers):
    with TemporaryDirectory() as directory:
        path = Path(directory) / "property.sqlite"
        connection = open_database(path)
        create_game(connection, game())
        events = [event(), *number_events(numbers)]
        append_events(connection, "g", events)
        connection.close()
        reopened = open_database(path)
        try:
            assert read_events(reopened, "g") == events
            rows = read_events(reopened, "g")
            rows[0]["payload"]["deal_id"] = "mutated copy"
            assert read_events(reopened, "g") == events
        finally:
            reopened.close()


def number_events(numbers):
    return [
        tool_event(seq=index + 1, args={"value": value})
        for index, value in enumerate(numbers)
    ]
