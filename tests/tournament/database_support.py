"""T15 测试的显式可信建连适配，不改变引擎连接或测试安全断言。"""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from sqlite3 import Connection

from pkddz.tournament.runner import BoundDatabase, open_track_database


@contextmanager
def bound_database(path: Path) -> Iterator[tuple[BoundDatabase, Connection]]:
    """同时提供批准的调度绑定及同一真实连接，供原 store/engine 断言使用。"""
    with open_track_database(path) as database:
        yield database, database.connection
