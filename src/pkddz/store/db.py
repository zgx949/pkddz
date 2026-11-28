"""store IO 边界：SQLite 连接、WAL 和可回滚的版本迁移。"""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from pkddz.store.models import SchemaVersionError

SCHEMA_VERSION = 3
_TIMESTAMP_VERSION = 2
_CALL_TABLE = """CREATE TABLE llm_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    game_id TEXT NOT NULL REFERENCES games(id), turn_id INTEGER NOT NULL,
    seat INTEGER NOT NULL CHECK (seat BETWEEN 0 AND 2), agent_id TEXT NOT NULL,
    request_json TEXT NOT NULL, response_json TEXT, input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL, cost_usd REAL NOT NULL,
    latency_ms INTEGER NOT NULL, error TEXT, ts TEXT)"""
_SCHEMA = (
    """CREATE TABLE dealsets (
        id TEXT PRIMARY KEY, seed TEXT, count INTEGER, rules_version TEXT,
        json TEXT, created_at TEXT)""",
    """CREATE TABLE deals (
        id TEXT PRIMARY KEY, dealset_id TEXT, idx INTEGER, hands_json TEXT,
        bottom_json TEXT, landlord_seat INTEGER)""",
    """CREATE TABLE agents (
        id TEXT PRIMARY KEY, provider TEXT, model_id TEXT, params_json TEXT,
        prompt_version TEXT, config_hash TEXT)""",
    """CREATE TABLE tracks (
        id TEXT PRIMARY KEY, name TEXT, dealset_id TEXT, agent_ids_json TEXT,
        config_json TEXT)""",
    """CREATE TABLE games (
        id TEXT PRIMARY KEY, track_id TEXT NOT NULL, deal_id TEXT NOT NULL,
        perm_idx INTEGER NOT NULL CHECK (perm_idx BETWEEN 0 AND 5),
        seat_map_json TEXT NOT NULL, status TEXT NOT NULL, result_json TEXT,
        started_at TEXT, finished_at TEXT)""",
    """CREATE TABLE events (
        game_id TEXT NOT NULL REFERENCES games(id),
        seq INTEGER NOT NULL CHECK (seq >= 0), type TEXT NOT NULL,
        payload_json TEXT NOT NULL, ts TEXT NOT NULL,
        game_clock_ms INTEGER NOT NULL CHECK (game_clock_ms >= 0),
        PRIMARY KEY (game_id, seq))""",
    """CREATE TABLE action_requests (
        game_id TEXT NOT NULL REFERENCES games(id), request_id TEXT NOT NULL,
        response_json TEXT NOT NULL, PRIMARY KEY (game_id, request_id))""",
    """CREATE TABLE llm_calls (
        id TEXT PRIMARY KEY, game_id TEXT NOT NULL REFERENCES games(id),
        turn_id INTEGER NOT NULL, seat INTEGER NOT NULL CHECK (seat BETWEEN 0 AND 2),
        agent_id TEXT NOT NULL, request_json TEXT NOT NULL, response_json TEXT,
        input_tokens INTEGER NOT NULL, output_tokens INTEGER NOT NULL,
        cost_usd REAL NOT NULL, latency_ms INTEGER NOT NULL, error TEXT)""",
    """CREATE TABLE credentials (
        token_hash TEXT PRIMARY KEY, game_id TEXT REFERENCES games(id),
        seat INTEGER, expires_at TEXT)""",
    """CREATE TRIGGER events_no_update BEFORE UPDATE ON events
        BEGIN SELECT RAISE(ABORT, 'events are append-only'); END""",
    """CREATE TRIGGER events_no_delete BEFORE DELETE ON events
        BEGIN SELECT RAISE(ABORT, 'events are append-only'); END""",
)


def open_database(path: Path) -> sqlite3.Connection:
    """打开磁盘库并迁移；调用方负责 close，失败会关闭连接。

    Args:
        path: 已存在父目录中的 SQLite 文件路径。

    Returns:
        开启 WAL/外键并使用 sqlite3.Row 的连接。

    Raises:
        sqlite3.Error: 文件、WAL 或迁移失败。
        SchemaVersionError: 数据库来自更新的程序。
    """
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        # REPLACE 的隐式 DELETE 也必须触发 events_no_delete，保护已有事实。
        connection.execute("PRAGMA recursive_triggers = ON")
        migrate(connection)
    except (sqlite3.Error, SchemaVersionError):
        connection.close()
        raise
    return connection


@contextmanager
def transaction(connection: sqlite3.Connection) -> Iterator[None]:
    """用写锁包住一组操作；任何异常回滚，嵌套调用使用保存点。

    Args:
        connection: open_database 返回的连接；不可跨线程共享。

    Yields:
        无返回值；SQLite 错误向上传播。
    """
    if connection.in_transaction:
        with _savepoint(connection):
            yield
        return
    # 先取得写锁再读下一个 seq，避免两个连接同时接受同一序号。
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        yield


@contextmanager
def _savepoint(connection: sqlite3.Connection) -> Iterator[None]:
    connection.execute("SAVEPOINT store_write")
    succeeded = False
    try:
        yield
        succeeded = True
    finally:
        if not succeeded:
            connection.execute("ROLLBACK TO store_write")
        connection.execute("RELEASE store_write")


def migrate(connection: sqlite3.Connection) -> None:
    """在同一事务升级 user_version；未知未来版本拒绝且不更改表。

    v1 是 03 §8 的表；v2 增加原调用时间；v3 按 Q012 使用自增调用 ID，
    将早期文本 ID 换为原 rowid，保留原插入顺序及调用内容。旧 ts 为 NULL，
    导出时显式报资料缺失。全部迁移失败均保留原版本与原数据。
    """
    with transaction(connection):
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise SchemaVersionError(f"不支持数据库版本 {version}")
        if version == 0:
            _create_schema(connection)
        if version < _TIMESTAMP_VERSION:
            connection.execute("ALTER TABLE llm_calls ADD COLUMN ts TEXT")
            connection.execute("PRAGMA user_version = 2")
        if version < SCHEMA_VERSION:
            _upgrade_call_ids(connection)


def _create_schema(connection: sqlite3.Connection) -> None:
    for statement in _SCHEMA:
        connection.execute(statement)
    connection.execute("PRAGMA user_version = 1")


def _upgrade_call_ids(connection: sqlite3.Connection) -> None:
    connection.execute("ALTER TABLE llm_calls RENAME TO llm_calls_v2")
    connection.execute(_CALL_TABLE)
    connection.execute(
        """INSERT INTO llm_calls SELECT rowid, game_id, turn_id, seat, agent_id,
        request_json, response_json, input_tokens, output_tokens, cost_usd,
        latency_ms, error, ts FROM llm_calls_v2 ORDER BY rowid"""
    )
    connection.execute("DROP TABLE llm_calls_v2")
    connection.execute("PRAGMA user_version = 3")
