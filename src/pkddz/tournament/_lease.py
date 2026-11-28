"""tournament 可信建连、不可变身份绑定及两段式单库调度租约。"""

import fcntl
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from os import stat_result
from pathlib import Path
from types import TracebackType
from typing import Self

from pkddz.store import SCHEMA_VERSION, open_database
from pkddz.tournament.config import ConfigError

# 不可变私有哨兵；不维护连接注册表，不接受调用方自报 inode 作为证明。
_FACTORY_TOKEN = object()


@dataclass(frozen=True)
class _ConnectionBinding:
    connection: sqlite3.Connection
    path: Path
    dev: int
    ino: int
    token: object = field(repr=False)


@dataclass(frozen=True)
class BoundDatabase:
    """由 open_track_database 创建的只读连接身份，可作关闭连接的上下文。"""

    _binding: object = field(repr=False)

    def __post_init__(self) -> None:
        """拒绝调用方拼出的连接/文件身份；合法绑定只由可信工厂创建。"""
        _trusted_binding(self)

    @property
    def connection(self) -> sqlite3.Connection:
        """返回绑定的真实 SQLite 连接，供 store/engine 使用。"""
        return _trusted_binding(self).connection

    @property
    def path(self) -> Path:
        """返回建连时规范化的绝对路径。"""
        return _trusted_binding(self).path

    @property
    def dev(self) -> int:
        """返回可信建连边界记录的设备标识。"""
        return _trusted_binding(self).dev

    @property
    def ino(self) -> int:
        """返回可信建连边界记录的 inode 标识。"""
        return _trusted_binding(self).ino

    def __enter__(self) -> Self:
        """返回自身；退出时关闭真实连接，不额外开始 SQLite 事务。"""
        _trusted_binding(self)
        return self

    def __exit__(
        self,
        _exception_type: type[BaseException] | None,
        _exception: BaseException | None,
        _traceback: TracebackType | None,
    ) -> None:
        """在正常或异常退出时关闭连接。"""
        self.close()

    def close(self) -> None:
        """关闭真实 SQLite 连接；不修改事件或删除磁盘文件。"""
        self.connection.close()


def _trusted_binding(database: BoundDatabase) -> _ConnectionBinding:
    if type(database) is not BoundDatabase:
        raise ConfigError("赛事调度必须使用 open_track_database 创建的绑定连接")
    binding = getattr(database, "_binding", None)
    if type(binding) is not _ConnectionBinding or binding.token is not _FACTORY_TOKEN:
        raise ConfigError("赛事数据库身份绑定无效")
    return binding


def checked_database_path(path: Path) -> Path:
    """仅用于建连前：允许新文件，规范化符号链接并拒绝已知多硬链接库。"""
    if path == Path() or str(path) == ":memory:":
        raise ConfigError("赛事调度需要明确的磁盘数据库路径")
    resolved = path.resolve()
    try:
        links = resolved.stat().st_nlink
    except FileNotFoundError:
        return resolved
    if links != 1:
        raise ConfigError("赛事数据库不支持多硬链接，请使用单一数据库文件")
    return resolved


def open_track_database(path: Path) -> BoundDatabase:
    """通过既有 store 建连并立即绑定连接对象、主库路径和文件身份。

    已知多硬链接在 SQLite/WAL 打开前拒绝；新文件由 store 创建。
    只证明可信工厂及准入时的前序身份，不承诺防御事务中途的外部文件替换。
    """
    resolved = checked_database_path(path)
    connection = open_database(resolved)
    try:
        _verify_main_path(connection, resolved)
        metadata = _existing_file(resolved)
        binding = _ConnectionBinding(
            connection, resolved, metadata.st_dev, metadata.st_ino, _FACTORY_TOKEN
        )
        return BoundDatabase(binding)
    except (ConfigError, OSError, sqlite3.Error):
        connection.close()
        raise


def _existing_file(path: Path) -> stat_result:
    try:
        metadata = path.stat()
    except FileNotFoundError as error:
        raise ConfigError("已绑定的赛事数据库路径不存在") from error
    if metadata.st_nlink != 1:
        raise ConfigError("赛事数据库不支持多硬链接，请使用单一数据库文件")
    return metadata


def open_existing_track_database(path: Path) -> BoundDatabase:
    """仅附着当前 schema 的已有库；SQLite mode=rw 使检查后删除也不会新建。"""
    resolved = checked_database_path(path)
    before = _existing_file(resolved)
    if not resolved.is_file():
        raise ConfigError("赛事数据库必须是已有常规文件")
    connection = sqlite3.connect(f"{resolved.as_uri()}?mode=rw", uri=True)
    try:
        _configure_existing(connection)
        _verify_main_path(connection, resolved)
        after = _existing_file(resolved)
        if (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino):
            raise ConfigError("赛事数据库在建连期间已被替换")
        return BoundDatabase(
            _ConnectionBinding(
                connection, resolved, after.st_dev, after.st_ino, _FACTORY_TOKEN
            )
        )
    except (ConfigError, OSError, sqlite3.Error):
        connection.close()
        raise


def _configure_existing(connection: sqlite3.Connection) -> None:
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA recursive_triggers = ON")
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    tables = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'"
    ).fetchall()
    required = {"games", "events", "action_requests", "llm_calls"}
    if version != SCHEMA_VERSION or not required <= {row[0] for row in tables}:
        raise ConfigError("运行时需要当前版本且完整的赛事数据库，禁止隐式迁移")


def _verify_main_path(connection: sqlite3.Connection, path: Path) -> None:
    rows = connection.execute("PRAGMA database_list").fetchall()
    filename = next((row[2] for row in rows if row[1] == "main"), "")
    if not filename or Path(filename).resolve() != path:
        raise ConfigError("赛事连接的主库路径与可信绑定不符")


def _verify_bound_file(binding: _ConnectionBinding) -> None:
    metadata = _existing_file(binding.path)
    if (metadata.st_dev, metadata.st_ino) != (binding.dev, binding.ino):
        raise ConfigError("赛事数据库路径已指向不同文件")


@contextmanager
def runner_lease(database: BoundDatabase) -> Iterator[None]:
    """裸未知连接零 SQL 拒绝；取锁前后核验绑定身份，再准入业务操作。"""
    binding = _trusted_binding(database)
    _verify_bound_file(binding)
    path = Path(f"{binding.path}.runner.lock")
    with path.open("a+b") as lease:
        try:
            fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ConfigError("该数据库已有赛事调度运行") from error
        try:
            _verify_bound_file(binding)
            _verify_main_path(binding.connection, binding.path)
            yield
        finally:
            fcntl.flock(lease, fcntl.LOCK_UN)
