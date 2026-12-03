"""store 层 games 元数据和派生缓存读写，不折叠事件或判断胜负。"""

import sqlite3
from collections.abc import Sequence

from pydantic import TypeAdapter

from pkddz.store.db import transaction
from pkddz.store.models import GameCache, GameRecord, Status, StoreError
from pkddz.store.repo import decode_object, encode_json
from pkddz.store.security.redact import validate_scalar_secrets

_SEAT_MAP = TypeAdapter(dict[str, str])


def create_game(
    connection: sqlite3.Connection, game: GameRecord, *, secrets: Sequence[str] = ()
) -> None:
    """插入元数据；重复主键抛 IntegrityError，标量含显式密钥抛 StoreError。"""
    with transaction(connection):
        validate_scalar_secrets(
            (
                game.id,
                game.track_id,
                game.deal_id,
                game.status,
                game.started_at,
                game.finished_at,
                *game.seat_map.values(),
            ),
            secrets,
        )
        connection.execute(
            "INSERT INTO games VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                game.id,
                game.track_id,
                game.deal_id,
                game.perm_idx,
                encode_json(dict(game.seat_map), secrets),
                game.status,
                _result_json(game, secrets),
                game.started_at,
                game.finished_at,
            ),
        )


def update_game_cache(
    connection: sqlite3.Connection,
    game_id: str,
    cache: GameCache,
    *,
    secrets: Sequence[str] = (),
) -> None:
    """保存派生缓存；游戏不存在或标量含显式密钥抛 StoreError，不触碰事件。"""
    with transaction(connection):
        validate_scalar_secrets(
            (game_id, cache.status, cache.started_at, cache.finished_at), secrets
        )
        cursor = connection.execute(
            """UPDATE games SET status = ?, result_json = ?, started_at = ?,
                finished_at = ? WHERE id = ?""",
            (
                cache.status,
                _result_json(cache, secrets),
                cache.started_at,
                cache.finished_at,
                game_id,
            ),
        )
        if cursor.rowcount != 1:
            raise StoreError(f"游戏不存在: {game_id}")


def _result_json(cache: GameCache, secrets: Sequence[str]) -> str | None:
    if cache.result is None:
        return None
    return encode_json(cache.result, secrets)


def read_game(connection: sqlite3.Connection, game_id: str) -> GameRecord | None:
    """读取元数据和派生缓存；不存在时返回 None。"""
    row = connection.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
    if row is None:
        return None
    return _game_record(row)


def list_games(
    connection: sqlite3.Connection, *, statuses: Sequence[Status] = ()
) -> list[GameRecord]:
    """按游戏 ID 稳定列出各局；传 PLAYING/SUSPENDED 可供上层恢复扫描。"""
    rows = connection.execute("SELECT * FROM games ORDER BY id").fetchall()
    games = [_game_record(row) for row in rows]
    if not statuses:
        return games
    return [game for game in games if game.status in statuses]


def _game_record(row: sqlite3.Row) -> GameRecord:
    result = None
    if row["result_json"] is not None:
        result = decode_object(row["result_json"])
    return GameRecord(
        id=row["id"],
        track_id=row["track_id"],
        deal_id=row["deal_id"],
        perm_idx=row["perm_idx"],
        seat_map=_SEAT_MAP.validate_json(row["seat_map_json"]),
        status=row["status"],
        result=result,
        started_at=row["started_at"],
        finished_at=row["finished_at"],
    )
