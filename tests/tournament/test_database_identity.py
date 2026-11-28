"""T15 F1：可信建连绑定与已有连接文件身份失配在业务 SQL 前拒绝。"""

import os
import sqlite3
from contextlib import closing
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest
from test_config import demo_track

from pkddz.tournament._lease import runner_lease
from pkddz.tournament.config import ConfigError
from pkddz.tournament.runner import BoundDatabase, open_track_database, run_track


@pytest.mark.parametrize("mode", ["missing", "different_file", "multiple_links"])
async def test_bound_connection_identity_attack_is_zero_sql(tmp_path, mode):
    track = demo_track(tmp_path)
    path = tmp_path / "original.db"
    with open_track_database(path) as database:
        connection = database.connection
        _marker(connection)
        moved, alias = _attack(path, mode)
        assert moved.samefile(alias) and moved.stat().st_nlink == 2
        assert (moved.stat().st_dev, moved.stat().st_ino) == (
            database.dev,
            database.ino,
        )
        assert (
            connection.execute("SELECT value FROM marker").fetchone()[0]
            == "old backing file"
        )
        statements = []
        connection.set_trace_callback(statements.append)
        with pytest.raises(ConfigError), runner_lease(database):
            pytest.fail("已有绑定的失配文件不得取得租约")
        with pytest.raises(ConfigError):
            await run_track(database, track)
        assert statements == []
        assert not Path(f"{path}.runner.lock").exists()


def _marker(connection):
    connection.execute("CREATE TABLE marker(value TEXT)")
    connection.execute("INSERT INTO marker VALUES('old backing file')")
    connection.commit()


def _attack(path, mode):
    alias = path.parent / "alias.db"
    moved = path
    os.link(path, alias)
    if mode != "multiple_links":
        moved = path.parent / "moved.db"
        path.rename(moved)
    if mode == "different_file":
        with closing(sqlite3.connect(path)) as replacement:
            replacement.execute("CREATE TABLE different(value TEXT)")
            replacement.commit()
        assert path.stat().st_nlink == 1
        assert not path.samefile(moved)
    return moved, alias


@pytest.mark.parametrize(
    "mode", ["stable", "missing", "different_file", "multiple_links"]
)
async def test_bare_connections_rejected_before_sql_and_lock(tmp_path, mode):
    track = demo_track(tmp_path)
    path = tmp_path / "original.db"
    with closing(sqlite3.connect(path)) as connection:
        _marker(connection)
        if mode != "stable":
            _attack(path, mode)
        statements = []
        connection.set_trace_callback(statements.append)
        with pytest.raises(ConfigError), runner_lease(connection):
            pytest.fail("裸连接不得取得调度租约")
        with pytest.raises(ConfigError):
            await run_track(connection, track)
        assert statements == []
        assert not Path(f"{path}.runner.lock").exists()


def test_factory_identity_readonly_close_and_normal_lease(tmp_path):
    path = tmp_path / "stable.db"
    with open_track_database(path) as database:
        connection = database.connection
        assert type(connection) is sqlite3.Connection
        assert database.path == path.resolve()
        assert (database.dev, database.ino) == (path.stat().st_dev, path.stat().st_ino)
        with pytest.raises(FrozenInstanceError):
            database.path = tmp_path / "other.db"
        with runner_lease(database):
            assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    with pytest.raises(sqlite3.ProgrammingError):
        connection.execute("SELECT 1")


def test_factory_exception_closes_connection(tmp_path):
    with pytest.raises(RuntimeError), open_track_database(tmp_path / "closed.db") as db:
        connection = db.connection
        raise RuntimeError("synthetic failure")
    with pytest.raises(sqlite3.ProgrammingError):
        connection.execute("SELECT 1")


@pytest.mark.parametrize("path", [Path(), Path(":memory:")])
def test_empty_or_memory_paths_are_not_bound(path):
    with pytest.raises(ConfigError):
        open_track_database(path)


def test_binding_cannot_be_forged_from_public_fields(tmp_path):
    with open_track_database(tmp_path / "real.db") as database:
        public_values = (database.connection, database.path, database.dev, database.ino)
        with pytest.raises(ConfigError):
            BoundDatabase(public_values)
    forged = object.__new__(BoundDatabase)
    with pytest.raises(ConfigError), runner_lease(forged):
        pytest.fail("没有工厂凭据的对象不得取得租约")
