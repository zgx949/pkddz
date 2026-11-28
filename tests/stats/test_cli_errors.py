import json
import sqlite3
from pathlib import Path

import pytest
from stats_cli_fixtures import decode_records, invoke_cli
from stats_fixtures import finish_all, initialize, snapshots

from pkddz import _stats_cli
from pkddz.stats import build_scoreboard, render_json
from pkddz.store import (
    SCHEMA_VERSION,
    append_events,
    create_game,
    list_games,
    read_events,
)


@pytest.mark.parametrize(
    "arguments",
    [
        [],
        ["main", "--seed", "sk-private-seed"],
        ["main", "--resamples", "4999"],
        ["main", "--resamples", "sk-private-count"],
        ["main", "--format", "sk-private-format"],
        ["main", "--sk-private-option"],
        ["main", "sk-private-extra"],
        ["main", "--compare-with"],
        ["main", "--database"],
    ],
)
def test_parse_errors_are_fixed_and_do_not_echo_input(arguments):
    result = invoke_cli(["stats", *arguments])
    assert result.exit_code == 2
    assert result.stdout == ""
    assert "统计参数无效" in result.stderr
    assert "sk-private" not in result.output
    assert "4999" not in result.output
    assert "Traceback" not in result.output


def test_missing_database_is_not_created_and_path_is_not_echoed(tmp_path):
    path = tmp_path / "sk-private-directory" / "sk-private.sqlite"
    result = invoke_cli(["stats", "sk-private-track", "--database", str(path)])
    assert_runtime_failure(result)
    assert not path.parent.exists()


def test_path_query_text_cannot_change_readonly_uri_mode(tmp_path):
    path = tmp_path / "sk-private?mode=rwc#database.sqlite"
    result = invoke_cli(["stats", "main", "--database", str(path)])
    assert_runtime_failure(result)
    assert not path.exists()
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("content", [b"", b"sk-private-not-a-sqlite-database"])
def test_invalid_database_is_never_initialized_or_overwritten(tmp_path, content):
    path = tmp_path / "sk-private.sqlite"
    path.write_bytes(content)
    result = invoke_cli(["stats", "sk-private-track", "--database", str(path)])
    assert_runtime_failure(result)
    assert path.read_bytes() == content


def test_future_schema_is_not_migrated_or_modified(connection):
    connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    path = database_path(connection)
    before = path.read_bytes()
    result = invoke_cli(["stats", "sk-private-track", "--database", str(path)])
    assert_runtime_failure(result)
    assert path.read_bytes() == before
    assert connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION + 1


def test_empty_database_returns_explicit_error(connection):
    result = invoke_cli(
        ["stats", "sk-private-track", "--database", str(database_path(connection))]
    )
    assert_runtime_failure(result)
    assert list_games(connection) == []


def test_incompatible_table_shape_does_not_print_traceback_or_row(tmp_path):
    path = tmp_path / "sk-private-schema.sqlite"
    with sqlite3.connect(path) as connection:
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        connection.execute("CREATE TABLE games (id TEXT)")
        connection.execute("INSERT INTO games VALUES (?)", ("sk-private-row",))
    before = path.read_bytes()
    result = invoke_cli(["stats", "main", "--database", str(path)])
    assert_runtime_failure(result)
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "kind", ["stale_nonterminal", "duplicate_slot", "bad_cache", "extra_terminal"]
)
def test_dirty_target_data_is_rejected_without_prefilter_or_error_leak(
    connection, kind
):
    initialize(connection, count=1)
    finish_all(connection)
    corrupt(connection, kind)
    path = database_path(connection)
    before = path.read_bytes()
    result = invoke_cli(["stats", "main", "--database", str(path), "--format", "json"])
    assert_runtime_failure(result)
    assert path.read_bytes() == before


def corrupt(connection, kind):
    game = list_games(connection)[0]
    if kind == "duplicate_slot":
        create_game(connection, game.model_copy(update={"id": "sk-private-duplicate"}))
    elif kind == "extra_terminal":
        events = read_events(connection, game.id)
        extra = {**events[-1], "seq": len(events), "game_clock_ms": 999}
        extra["payload"] = {**extra["payload"], "fault_agent": "sk-private-fault"}
        append_events(connection, game.id, [extra])
    else:
        corrupt_cache(connection, game.id, kind)


def corrupt_cache(connection, game_id, kind):
    statement = "UPDATE games SET status = 'DEALT' WHERE id = ?"
    parameters = (game_id,)
    if kind == "bad_cache":
        statement = "UPDATE games SET result_json = ? WHERE id = ?"
        parameters = ('{"sk-private-cache":"sensitive sql data"}', game_id)
    with connection:
        connection.execute(statement, parameters)


def test_invalid_raw_event_and_call_json_never_leak(connection):
    initialize(connection, count=1)
    finish_all(connection)
    with connection:
        connection.execute(
            "UPDATE llm_calls SET request_json = ?", ("sk-private-json",)
        )
    result = invoke_cli(["stats", "main", "--database", str(database_path(connection))])
    assert_runtime_failure(result)


def test_unknown_comparison_track_does_not_echo_identifier(connection):
    initialize(connection, count=1)
    finish_all(connection)
    result = invoke_cli(
        [
            "stats",
            "main",
            "--compare-with",
            "sk-private-other",
            "--database",
            str(database_path(connection)),
            "--format",
            "csv",
        ]
    )
    assert_runtime_failure(result)


def database_path(connection):
    return Path(connection.execute("PRAGMA database_list").fetchone()[2])


def assert_runtime_failure(result):
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "统计失败" in result.stderr
    assert "sk-private" not in result.output
    assert "sensitive sql data" not in result.output
    assert "Traceback" not in result.output


class SnapshotProbe:
    """可变观测器：在首个读取后由另一个真实连接写入，以测试快照隔离。"""

    def __init__(self, writer):
        """保留原读取入口和独立写连接。"""
        self.writer = writer
        self.original = _stats_cli.list_games
        self.connection = None
        self.seen = None

    def games(self, connection):
        """确认只读事务，并在首次 SELECT 后提交并发日志改动。"""
        self.connection = connection
        assert connection.in_transaction
        assert connection.execute("PRAGMA query_only").fetchone()[0] == 1
        connection.execute("PRAGMA query_only = OFF")
        with pytest.raises(sqlite3.OperationalError):
            connection.execute("UPDATE games SET status = status")
        connection.execute("PRAGMA query_only = ON")
        records = self.original(connection)
        self.seen = tuple(records)
        with self.writer:
            self.writer.execute("UPDATE llm_calls SET input_tokens = 900000")
        return records


def test_one_readonly_transaction_sees_consistent_calls(connection, monkeypatch):
    initialize(connection, count=1)
    finish_all(connection)
    expected = json.loads(render_json(build_scoreboard(snapshots(connection), "main")))
    probe = SnapshotProbe(connection)
    monkeypatch.setattr(_stats_cli, "list_games", probe.games)
    result = invoke_cli(
        [
            "stats",
            "main",
            "--database",
            str(database_path(connection)),
            "--format",
            "json",
        ]
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout) == expected
    assert len(probe.seen) == 6
    assert (
        connection.execute("SELECT input_tokens FROM llm_calls").fetchone()[0] == 900000
    )
    with pytest.raises(sqlite3.ProgrammingError):
        probe.connection.execute("SELECT 1")


def test_recorded_explicit_zero_is_preserved_in_all_formats(connection):
    initialize(connection, count=1)
    finish_all(connection)
    with connection:
        connection.execute(
            "UPDATE llm_calls SET input_tokens=0, output_tokens=0, cost_usd=0 "
            "WHERE agent_id='a'"
        )
    inputs = snapshots(connection)
    before = build_scoreboard(inputs, "main")
    expected = json.loads(render_json(before))["rows"]
    for output_format in ("markdown", "csv", "json"):
        verify_zero_format(database_path(connection), output_format, expected)


def verify_zero_format(path, output_format, expected):
    result = invoke_cli(
        ["stats", "main", "--database", str(path), "--format", output_format]
    )
    assert result.exit_code == 0
    records = decode_records(result.stdout, output_format)
    assert records == expected
    row = next(item for item in records if item["agent_id"] == "a")
    assert row["recorded_cost_usd"] == 0.0
    assert row["accounting_complete"] is False
    assert row["exact_cost_usd"] is None
