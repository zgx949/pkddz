"""store 层冻结 credentials 表的 CRUD；此模块永远不接收明文 token。"""

import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

from pkddz.store.db import transaction
from pkddz.store.models import StoreError

__all__ = [
    "Credential",
    "create_credential",
    "delete_credential",
    "read_credential",
    "update_expiry",
]

_HASH = re.compile(r"[0-9a-f]{64}")
_SEATS = range(3)


@dataclass(frozen=True)
class Credential:
    """可信局/座位、SHA256 和 UTC 过期时间；不含 bearer 明文。"""

    token_hash: str
    game_id: str
    seat: int
    expires_at: datetime

    def __post_init__(self) -> None:
        """拒绝不完整或损坏的存储记录，错误不回显字段。"""
        if not _HASH.fullmatch(self.token_hash) or not self.game_id:
            raise StoreError("Invalid credential record")
        if type(self.seat) is not int or self.seat not in _SEATS:
            raise StoreError("Invalid credential record")
        if self.expires_at.tzinfo is None or self.expires_at.utcoffset() is None:
            raise StoreError("Invalid credential expiry")


def create_credential(connection: sqlite3.Connection, record: Credential) -> None:
    """事务插入现有表；重复 hash 或不存在的局由 SQLite 拒绝。"""
    with transaction(connection):
        connection.execute(
            "INSERT INTO credentials VALUES (?, ?, ?, ?)",
            (
                record.token_hash,
                record.game_id,
                record.seat,
                record.expires_at.astimezone(UTC).isoformat(),
            ),
        )


def read_credential(
    connection: sqlite3.Connection, token_hash: str
) -> Credential | None:
    """按 hash 读取；未知返回 None，损坏记录 fail closed 且不回显原值。"""
    if not _HASH.fullmatch(token_hash):
        raise StoreError("Invalid credential hash")
    row = connection.execute(
        "SELECT * FROM credentials WHERE token_hash = ?", (token_hash,)
    ).fetchone()
    if row is None:
        return None
    return _decode(row)


def _decode(row: sqlite3.Row) -> Credential:
    expiry = None
    try:
        expiry = datetime.fromisoformat(row["expires_at"])
    except (TypeError, ValueError):
        expiry = None
    if expiry is None:
        raise StoreError("Invalid credential record")
    return Credential(row["token_hash"], row["game_id"], row["seat"], expiry)


def update_expiry(
    connection: sqlite3.Connection, token_hash: str, expires_at: datetime
) -> None:
    """只修改有效记录的过期时间，不改变可信身份；不存在时安全拒绝。"""
    with transaction(connection):
        record = read_credential(connection, token_hash)
        if record is None:
            raise StoreError("Credential unavailable")
        updated = Credential(token_hash, record.game_id, record.seat, expires_at)
        connection.execute(
            "UPDATE credentials SET expires_at = ? WHERE token_hash = ?",
            (updated.expires_at.astimezone(UTC).isoformat(), token_hash),
        )


def delete_credential(connection: sqlite3.Connection, token_hash: str) -> None:
    """幂等撤销 hash；不删除或更改任何游戏事实。"""
    if not _HASH.fullmatch(token_hash):
        raise StoreError("Invalid credential hash")
    with transaction(connection):
        connection.execute(
            "DELETE FROM credentials WHERE token_hash = ?", (token_hash,)
        )
