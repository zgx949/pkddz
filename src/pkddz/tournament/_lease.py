"""tournament 单数据库调度租约，不占用 SQLite 跨 await 事务。"""

import fcntl
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from pkddz.tournament.config import ConfigError


@contextmanager
def runner_lease(connection: sqlite3.Connection) -> Iterator[None]:
    """拒绝同一磁盘库上的重叠调度；进程退出自动释放，无陈旧锁恢复问题。"""
    database = connection.execute("PRAGMA database_list").fetchone()[2]
    if not database:
        raise ConfigError("赛事调度需要磁盘 SQLite 以保证恢复与独占")
    path = Path(f"{database}.runner.lock")
    with path.open("a+b") as lease:
        try:
            fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ConfigError("该数据库已有赛事调度运行") from error
        try:
            yield
        finally:
            fcntl.flock(lease, fcntl.LOCK_UN)
