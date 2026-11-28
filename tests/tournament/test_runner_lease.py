"""T15 F1：硬链接策略在连接前拒绝，普通别名维持单库租约与异常释放。"""

import asyncio
import os
from decimal import Decimal
from pathlib import Path

import pytest
from database_support import bound_database
from test_config import DEMO_PATH, changed_track, demo_track
from typer.testing import CliRunner

from pkddz.cli import app
from pkddz.store import read_events
from pkddz.tournament._bot import bot_step
from pkddz.tournament._lease import runner_lease
from pkddz.tournament.config import ConfigError
from pkddz.tournament.runner import (
    CostSnapshot,
    RunnerHooks,
    open_track_database,
    run_file,
    run_track,
)


@pytest.mark.parametrize(
    "alias", ["same", "relative", "symlink", "parent_symlink", "hardlink"]
)
def test_samefile_lease_policy_and_exception_release(tmp_path, alias):
    path = tmp_path / "lease.db"
    with open_track_database(path) as first:
        other = _alias(path, alias)
        assert path.samefile(other)
        if alias == "hardlink":
            _hardlink_rejected(first, other)
            return
        with open_track_database(other) as second:
            _normal_lease_assertions(first, second)


def _normal_lease_assertions(first, second):
    with runner_lease(first), pytest.raises(ConfigError), runner_lease(second):
        pytest.fail("两个同库租约不得同时进入")
    with pytest.raises(RuntimeError), runner_lease(first):
        raise RuntimeError("synthetic failure")
    with runner_lease(second):
        pass


def _alias(path, alias):
    if alias == "same":
        return path
    if alias == "relative":
        return Path(os.path.relpath(path))
    other = path.parent / "alias.db"
    if alias == "hardlink":
        os.link(path, other)
    elif alias == "parent_symlink":
        directory = path.parent / "directory"
        directory.symlink_to(path.parent, target_is_directory=True)
        other = directory / path.name
    else:
        other.symlink_to(path)
    return other


def _hardlink_rejected(first, alias):
    with pytest.raises(ConfigError, match="多硬链接"), runner_lease(first):
        pytest.fail("硬链接库不得进入首个租约")
    with pytest.raises(ConfigError, match="多硬链接"), open_track_database(alias):
        pytest.fail("硬链接别名不得进入租约")


async def test_live_runner_hardlink_alias_rejected_before_wal_access(tmp_path):
    track = changed_track(demo_track(tmp_path), max_parallel_games=1)
    path = tmp_path / "original.db"
    alias = tmp_path / "alias.db"
    entered = asyncio.Event()
    hold = asyncio.Event()

    async def step(driver, agent):
        await bot_step(driver, agent)
        entered.set()
        await hold.wait()

    hooks = RunnerHooks(step, lambda *_: CostSnapshot(Decimal(0), cost_complete=True))
    with bound_database(path) as (database, connection):
        first = asyncio.create_task(run_track(database, track, hooks=hooks))
        await asyncio.wait_for(entered.wait(), 5)
        os.link(path, alias)
        assert path.samefile(alias)
        try:
            with pytest.raises(ConfigError, match="多硬链接"):
                await run_file(DEMO_PATH, alias, tmp_path)
            assert not Path(f"{alias}-wal").exists()
        finally:
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        game_id = connection.execute("SELECT id FROM games").fetchone()[0]
        assert read_events(connection, game_id)[-1]["type"] == "TurnSuspended"


def test_cli_rejects_hardlink_database_without_creating_alias_wal(tmp_path):
    demo_track(tmp_path)
    path = tmp_path / "original.db"
    with open_track_database(path):
        pass
    alias = _alias(path, "hardlink")
    result = CliRunner().invoke(
        app,
        ["run", str(DEMO_PATH), "--data-root", str(tmp_path), "--database", str(alias)],
    )
    assert result.exit_code == 1
    assert "启动失败" in result.output
    assert not Path(f"{alias}-wal").exists()
