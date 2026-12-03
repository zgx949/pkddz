"""store 层事件与幂等记录的原子追加；不执行 engine 校验或判罚。"""

import json
import sqlite3
from collections.abc import Mapping, Sequence

from pydantic import JsonValue, TypeAdapter

from pkddz.store.db import transaction
from pkddz.store.models import ActionRequest, JsonObject, StoredEvent, StoreError
from pkddz.store.security.redact import redact, validate_scalar_secrets

_OBJECT = TypeAdapter(dict[str, JsonValue])


def encode_json(value: JsonValue, secrets: Sequence[str] = ()) -> str:
    """将脱敏后的 JSON 编码为确定性文本；非有限数或非法 JSON 抛 ValueError。"""
    return json.dumps(
        redact(value, secrets=secrets),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def decode_object(value: str) -> JsonObject:
    """读取 JSON 对象；结构损坏通过 pydantic 验证异常向上传播。"""
    return _OBJECT.validate_json(value)


def append_events(
    connection: sqlite3.Connection,
    game_id: str,
    events: Sequence[Mapping[str, JsonValue]],
    *,
    request: ActionRequest | None = None,
    secrets: Sequence[str] = (),
) -> None:
    """按连续 seq 追加同局事件，并将首次响应放入同一事务。

    FR-ENG-03：重复 request_id 抛 sqlite3.IntegrityError，整批事件回滚；
    上层可先 read_action_request 返回原结果，存储层不作提交/判罚决定。
    事件字段使用 05 wire JSON；上层用现有 Event 模型验证 payload 语义。

    Raises:
        StoreError: 跨局、序号冲突或 SQL 标量包含显式密钥。
        sqlite3.IntegrityError: 不存在的游戏或重复幂等键。
    """
    with transaction(connection):
        validate_scalar_secrets((game_id,), secrets)
        _require_game(connection, game_id)
        next_seq = _next_seq(connection, game_id)
        for raw in events:
            _insert_event(connection, game_id, next_seq, raw, secrets)
            next_seq += 1
        if request is not None:
            validate_scalar_secrets((request.request_id,), secrets)
            connection.execute(
                "INSERT INTO action_requests VALUES (?, ?, ?)",
                (game_id, request.request_id, encode_json(request.response, secrets)),
            )


def _require_game(connection: sqlite3.Connection, game_id: str) -> None:
    exists = connection.execute(
        "SELECT 1 FROM games WHERE id = ?", (game_id,)
    ).fetchone()
    if exists is None:
        raise StoreError(f"游戏不存在: {game_id}")


def _next_seq(connection: sqlite3.Connection, game_id: str) -> int:
    row = connection.execute(
        "SELECT COALESCE(MAX(seq) + 1, 0) FROM events WHERE game_id = ?", (game_id,)
    ).fetchone()
    return int(row[0])


def _insert_event(
    connection: sqlite3.Connection,
    game_id: str,
    next_seq: int,
    raw: Mapping[str, JsonValue],
    secrets: Sequence[str],
) -> None:
    event = StoredEvent.model_validate(raw)
    if event.game_id != game_id or event.seq != next_seq:
        raise StoreError("事件 game_id 不一致或 seq 断号、重复、乱序")
    validate_scalar_secrets((event.type, event.ts), secrets)
    connection.execute(
        "INSERT INTO events VALUES (?, ?, ?, ?, ?, ?)",
        (
            game_id,
            event.seq,
            event.type,
            encode_json(event.payload, secrets),
            event.ts,
            event.game_clock_ms,
        ),
    )


def read_events(
    connection: sqlite3.Connection, game_id: str, *, from_seq: int = 0
) -> list[JsonObject]:
    """按 seq 读取同局 wire JSON；from_seq 包含边界，负值抛 StoreError。"""
    if from_seq < 0:
        raise StoreError("from_seq 不能为负数")
    rows = connection.execute(
        "SELECT * FROM events WHERE game_id = ? AND seq >= ? ORDER BY seq",
        (game_id, from_seq),
    ).fetchall()
    return [_event_json(row) for row in rows]


def _event_json(row: sqlite3.Row) -> JsonObject:
    return {
        "game_id": row["game_id"],
        "seq": row["seq"],
        "type": row["type"],
        "payload": decode_object(row["payload_json"]),
        "ts": row["ts"],
        "game_clock_ms": row["game_clock_ms"],
    }


def read_action_request(
    connection: sqlite3.Connection, game_id: str, request_id: str
) -> JsonObject | None:
    """读取首次提交响应；未处理返回 None，不跨游戏共享幂等结果。"""
    row = connection.execute(
        "SELECT response_json FROM action_requests "
        "WHERE game_id = ? AND request_id = ?",
        (game_id, request_id),
    ).fetchone()
    if row is None:
        return None
    return decode_object(row["response_json"])
