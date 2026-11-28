import sqlite3

import pytest
from store_fixtures import call, event, game

from pkddz.store import (
    SCHEMA_VERSION,
    SchemaVersionError,
    StoreError,
    append_events,
    append_llm_call,
    create_game,
    migrate,
    open_database,
    read_events,
    read_llm_calls,
    transaction,
)


def test_schema_wal_version_and_idempotent_migration(database):
    tables = database.execute("SELECT name FROM sqlite_master WHERE type='table'")
    assert {row[0] for row in tables} == {
        "dealsets",
        "deals",
        "agents",
        "tracks",
        "games",
        "events",
        "action_requests",
        "llm_calls",
        "credentials",
    }
    assert database.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert database.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert database.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    append_events(database, "g", [event()])
    migrate(database)
    assert read_events(database, "g") == [event()]


def test_future_schema_is_rejected_without_downgrade(tmp_path):
    path = tmp_path / "future.sqlite"
    with sqlite3.connect(path) as raw:
        raw.execute("PRAGMA user_version = 99")
        raw.execute("CREATE TABLE future (value TEXT)")
        raw.execute("INSERT INTO future VALUES ('preserved')")
    with pytest.raises(SchemaVersionError, match="99"):
        open_database(path)
    with sqlite3.connect(path) as raw:
        assert raw.execute("PRAGMA user_version").fetchone()[0] == 99
        assert raw.execute("SELECT value FROM future").fetchone()[0] == "preserved"


def test_failed_initial_migration_is_atomic(tmp_path):
    path = tmp_path / "conflict.sqlite"
    with sqlite3.connect(path) as raw:
        raw.execute("CREATE TABLE deals (existing TEXT)")
    with pytest.raises(sqlite3.OperationalError, match="already exists"):
        open_database(path)
    with sqlite3.connect(path) as raw:
        tables = raw.execute("SELECT name FROM sqlite_master WHERE type='table'")
        assert [row[0] for row in tables] == ["deals"]
        assert raw.execute("PRAGMA user_version").fetchone()[0] == 0


def test_v1_migrates_without_fabricating_call_time(tmp_path):
    path = tmp_path / "legacy.sqlite"
    connection = open_database(path)
    create_game(connection, game())
    append_events(connection, "g", [event()])
    append_llm_call(connection, call())
    with connection:
        connection.execute("ALTER TABLE llm_calls DROP COLUMN ts")
        connection.execute("PRAGMA user_version = 1")
    connection.close()
    reopened = open_database(path)
    try:
        assert read_events(reopened, "g") == [event()]
        assert reopened.execute("SELECT ts FROM llm_calls").fetchone()[0] is None
        with pytest.raises(StoreError, match="缺少原调用 ts"):
            read_llm_calls(reopened, "g")
        assert reopened.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    finally:
        reopened.close()


def test_failed_v1_upgrade_preserves_version_and_data(tmp_path):
    path = tmp_path / "bad-v1.sqlite"
    with sqlite3.connect(path) as raw:
        raw.execute("PRAGMA user_version = 1")
        raw.execute("CREATE TABLE preserved (value TEXT)")
        raw.execute("INSERT INTO preserved VALUES ('original')")
    with pytest.raises(sqlite3.OperationalError, match="no such table"):
        open_database(path)
    with sqlite3.connect(path) as raw:
        assert raw.execute("PRAGMA user_version").fetchone()[0] == 1
        assert raw.execute("SELECT value FROM preserved").fetchone()[0] == "original"


def test_second_connection_sees_only_committed_batch(tmp_path):
    path = tmp_path / "visible.sqlite"
    first, second = open_database(path), open_database(path)
    try:
        create_game(first, game())
        with transaction(first):
            append_events(first, "g", [event()])
            assert read_events(second, "g") == []
        assert read_events(second, "g") == [event()]
    finally:
        first.close()
        second.close()


def test_nested_failure_rolls_back_only_inner_batch(database):
    with transaction(database):
        append_events(database, "g", [event()])
        with pytest.raises(StoreError):
            append_events(database, "g", [event(seq=1), event(seq=5)])
        assert read_events(database, "g") == [event()]
    assert read_events(database, "g") == [event()]


def test_outer_failure_rolls_back_successful_nested_calls(database):
    with pytest.raises(RuntimeError, match="synthetic"), transaction(database):
        append_events(database, "g", [event()])
        append_llm_call(database, call())
        raise RuntimeError("synthetic process failure")
    assert read_events(database, "g") == []
    assert read_llm_calls(database, "g") == []


def test_two_writers_cannot_commit_same_sequence(tmp_path):
    path = tmp_path / "writers.sqlite"
    first, second = open_database(path), open_database(path)
    try:
        create_game(first, game())
        second.execute("PRAGMA busy_timeout = 0")
        with transaction(first):
            append_events(first, "g", [event()])
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                append_events(second, "g", [event()])
        with pytest.raises(StoreError, match="seq"):
            append_events(second, "g", [event()])
        assert read_events(second, "g") == [event()]
        append_events(second, "g", [event(seq=1)])
        assert read_events(first, "g") == [event(), event(seq=1)]
    finally:
        first.close()
        second.close()
