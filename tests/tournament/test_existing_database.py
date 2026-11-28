"""B1 已有库 mode=rw、schema/身份验证和跨进程协作租约反例。"""

import asyncio
import sqlite3
import sys
from contextlib import closing
from dataclasses import dataclass

import pytest

from pkddz.store import SCHEMA_VERSION
from pkddz.tournament import (
    ConfigError,
    open_existing_track_database,
    open_track_database,
    runner_lease,
)


def test_missing_database_is_not_created(tmp_path):
    path = tmp_path / "missing.db"
    with pytest.raises(ConfigError):
        open_existing_track_database(path)
    assert not path.exists()
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("alias", ["symlink", "hardlink"])
def test_existing_factory_alias_identity_and_hardlink_rejection(tmp_path, alias):
    path = tmp_path / "original.db"
    with open_track_database(path):
        pass
    other = tmp_path / "alias.db"
    if alias == "hardlink":
        other.hardlink_to(path)
        with pytest.raises(ConfigError, match="多硬链接"):
            open_existing_track_database(other)
        return
    other.symlink_to(path)
    with open_existing_track_database(other) as bound:
        assert bound.path == path.resolve()
        assert bound.ino == path.stat().st_ino


def test_existing_connection_pragmas_identity_and_original_factory(tmp_path):
    path = tmp_path / "existing space?#.db"
    with open_track_database(path) as created:
        assert created.connection.execute("PRAGMA user_version").fetchone()[0] == 3
    with open_existing_track_database(path) as bound:
        connection = bound.connection
        assert connection.row_factory is sqlite3.Row
        assert bound.path == path.resolve()
        assert bound.ino == path.stat().st_ino
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert connection.execute("PRAGMA recursive_triggers").fetchone()[0] == 1
        with runner_lease(bound):
            pass


@pytest.mark.parametrize("version", [0, SCHEMA_VERSION - 1, SCHEMA_VERSION + 1])
def test_wrong_schema_rejected_without_migration(tmp_path, version):
    path = tmp_path / "wrong.db"
    with closing(sqlite3.connect(path)) as connection:
        connection.execute(f"PRAGMA user_version = {version}")
        connection.execute("CREATE TABLE sentinel (value TEXT)")
        connection.commit()
    with pytest.raises(ConfigError):
        open_existing_track_database(path)
    with closing(sqlite3.connect(path)) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == version
        names = connection.execute("SELECT name FROM sqlite_master").fetchall()
        assert names == [("sentinel",)]


@pytest.mark.parametrize("case", ["zero", "missing-table"])
def test_empty_or_incomplete_database_is_rejected(tmp_path, case):
    path = tmp_path / "wrong.db"
    path.touch()
    if case == "missing-table":
        with open_track_database(path) as bound:
            bound.connection.execute("DROP TABLE action_requests")
    with pytest.raises(ConfigError):
        open_existing_track_database(path)
    with closing(sqlite3.connect(path)) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if case == "zero":
            assert version == 0
        else:
            assert version == SCHEMA_VERSION


DELETE_ON_CONNECT = """
import sqlite3, sys
from pathlib import Path
from pkddz.tournament import open_existing_track_database
path = Path(sys.argv[1])
def remove_before_sqlite_open(event, args):
    if event == 'sqlite3.connect':
        path.unlink()
sys.addaudithook(remove_before_sqlite_open)
try:
    open_existing_track_database(path)
except sqlite3.OperationalError:
    assert not path.exists()
else:
    raise AssertionError('mode=rw must not create after deletion')
"""


async def test_check_then_delete_race_does_not_create_database(tmp_path):
    path = tmp_path / "race.db"
    with open_track_database(path):
        pass
    result = await run_process(DELETE_ON_CONNECT, path)
    assert result.returncode == 0, result.stderr
    assert not path.exists()


LEASE_PROCESS = """
import sys
from pathlib import Path
from pkddz.tournament import ConfigError, open_existing_track_database, runner_lease
with open_existing_track_database(Path(sys.argv[1])) as database:
    try:
        with runner_lease(database):
            print('acquired')
    except ConfigError:
        print('blocked')
"""


@dataclass(frozen=True)
class ProcessResult:
    """隔离子进程的退出码和受控输出。"""

    returncode: int
    stdout: str
    stderr: str


async def run_process(program, path):
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        program,
        str(path),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), 10)
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    return ProcessResult(process.returncode, stdout.decode(), stderr.decode())


async def lease_process(path):
    return await run_process(LEASE_PROCESS, path)


async def test_runner_lease_is_cross_process_and_released(tmp_path):
    path = tmp_path / "lease.db"
    with open_track_database(path) as database, runner_lease(database):
        blocked = await lease_process(path)
        assert blocked.returncode == 0, blocked.stderr
        assert blocked.stdout.strip() == "blocked"
    acquired = await lease_process(path)
    assert acquired.returncode == 0, acquired.stderr
    assert acquired.stdout.strip() == "acquired"
