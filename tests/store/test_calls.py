import sqlite3

import pytest
from pydantic import ValidationError
from store_fixtures import call, event

from pkddz.store import append_events, append_llm_call, open_database, read_llm_calls
from pkddz.store.audit.audit import read_audit_records


def test_calls_survive_reopen_without_losing_usage_or_time(database, tmp_path):
    original = call(ts="2026-11-28T00:00:01.123+00:00")
    assigned = append_llm_call(database, original)
    database.close()
    reopened = open_database(tmp_path / "store.sqlite")
    try:
        assert read_llm_calls(reopened, "g") == [
            original.model_copy(update={"id": assigned})
        ]
        assert read_llm_calls(reopened, "missing") == []
    finally:
        reopened.close()


def test_duplicate_call_and_unknown_game_are_rejected(database):
    assigned = append_llm_call(database, call())
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        append_llm_call(database, call().model_copy(update={"id": assigned}))
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        append_llm_call(database, call("other", game_id="missing"))
    assert read_llm_calls(database, "g") == [call().model_copy(update={"id": assigned})]


def test_call_ids_are_autoincremented_and_not_reused(database):
    first = append_llm_call(database, call("first"))
    second = append_llm_call(database, call("second"))
    with database:
        database.execute("DELETE FROM llm_calls WHERE id = ?", (second,))
    third = append_llm_call(database, call("third"))
    assert first < second < third


@pytest.mark.parametrize(
    "timestamp",
    [
        "2026-11-28",
        "2026-11-28T00:00:00",
        "2026-11-28T08:00:00+08:00",
        "not-a-date",
    ],
)
def test_call_timestamp_must_be_explicit_utc(timestamp):
    with pytest.raises(ValidationError):
        call(ts=timestamp)


def test_audit_order_uses_persisted_instant_and_stable_ties(database, tmp_path):
    events = [
        event(ts="2026-11-28T00:00:00Z"),
        event(seq=1, ts="2026-11-28T00:00:02.000+00:00"),
    ]
    append_events(database, "g", events)
    append_llm_call(database, call("last", ts="2026-11-28T00:00:03Z"))
    append_llm_call(database, call("z-tie", ts="2026-11-28T00:00:02Z"))
    append_llm_call(database, call("a-tie", ts="2026-11-28T00:00:02+00:00"))
    append_llm_call(database, call("middle", ts="2026-11-28T00:00:01Z"))
    before = read_audit_records(database, "g")
    database.close()
    reopened = open_database(tmp_path / "store.sqlite")
    try:
        records = read_audit_records(reopened, "g")
        assert records == before
        assert_audit_order_and_call_fields(records)
        calls = read_llm_calls(reopened, "g")
        assert [row.request["call_marker"] for row in calls] == [
            "middle",
            "z-tie",
            "a-tie",
            "last",
        ]
    finally:
        reopened.close()


def assert_audit_order_and_call_fields(records):
    assert [row.kind for row in records] == [
        "event",
        "llm_call",
        "event",
        "llm_call",
        "llm_call",
        "llm_call",
    ]
    assert [row.data["type"] for row in records] == [
        "GameCreated",
        "llm_call",
        "GameCreated",
        "llm_call",
        "llm_call",
        "llm_call",
    ]
    calls = [row.data for row in records if row.kind == "llm_call"]
    assert [row["request"]["call_marker"] for row in calls] == [
        "middle",
        "z-tie",
        "a-tie",
        "last",
    ]
    assert records[1].data["usage"] == {"input_tokens": 123, "output_tokens": 12}
    assert set(records[1].data) == {
        "type",
        "turn_id",
        "seat",
        "request",
        "response",
        "usage",
        "cost_usd",
        "latency_ms",
        "error",
    }
