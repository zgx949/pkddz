"""store 层 LLM 调用日志持久化，原调用时刻独立于进程重启保存。"""

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from pydantic import JsonValue, TypeAdapter

from pkddz.store.db import transaction
from pkddz.store.models import LlmCall, StoreError, utc_timestamp
from pkddz.store.repo import encode_json
from pkddz.store.security.redact import validate_scalar_secrets

_JSON = TypeAdapter(JsonValue)
_PAGE_MAX = 501


@dataclass(frozen=True)
class LlmCallQuery:
    """只读 SQL 分页参数；seat 始终使用存储的引擎席位。"""

    after_id: int = 0
    limit: int = 200
    seat: int | None = None
    only_errors: bool = False
    models_only: bool = False


def append_llm_call(
    connection: sqlite3.Connection, call: LlmCall, *, secrets: Sequence[str] = ()
) -> int:
    """追加调用并返回 ID；主键/外键冲突抛 IntegrityError，密钥标量抛 StoreError。"""
    with transaction(connection):
        validate_scalar_secrets((call.game_id, call.agent_id, call.ts), secrets)
        cursor = connection.execute(
            "INSERT INTO llm_calls VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                call.id,
                call.game_id,
                call.turn_id,
                call.seat,
                call.agent_id,
                encode_json(call.request, secrets),
                encode_json(call.response, secrets),
                call.input_tokens,
                call.output_tokens,
                call.cost_usd,
                call.latency_ms,
                _redacted_error(call.error, secrets),
                call.ts,
            ),
        )
        if cursor.lastrowid is None:
            raise StoreError("调用日志未分配 ID")
        return cursor.lastrowid


def _redacted_error(error: str | None, secrets: Sequence[str]) -> str | None:
    if error is None:
        return None
    value = _JSON.validate_json(encode_json(error, secrets))
    return str(value)


def read_llm_calls(connection: sqlite3.Connection, game_id: str) -> list[LlmCall]:
    """按 UTC 时刻和自增 ID 重读调用；旧库缺少原时间抛 StoreError。"""
    rows = connection.execute(
        "SELECT * FROM llm_calls WHERE game_id = ? ORDER BY id", (game_id,)
    ).fetchall()
    calls = [_call_record(row) for row in rows]
    return sorted(calls, key=_call_timestamp)


def _call_timestamp(call: LlmCall) -> datetime:
    return utc_timestamp(call.ts)


def read_llm_call_page(
    connection: sqlite3.Connection,
    game_id: str,
    query: LlmCallQuery = LlmCallQuery(),
) -> list[LlmCall]:
    """按持久追加 ID 有界读取；调用者提供只读连接，不迁移或修改数据库。"""
    if (
        query.after_id < 0
        or not 1 <= query.limit <= _PAGE_MAX
        or query.seat not in (None, 0, 1, 2)
    ):
        raise StoreError("Invalid call cursor")
    rows = connection.execute(
        "SELECT * FROM llm_calls WHERE game_id = ? AND id > ? "
        "AND (? IS NULL OR seat = ?) AND (? = 0 OR error IS NOT NULL) "
        "AND (? = 0 OR COALESCE(json_extract(request_json, '$.model_id'), '') "
        "NOT IN ('greedy_bot', 'random_bot')) "
        "ORDER BY id LIMIT ?",
        (
            game_id,
            query.after_id,
            query.seat,
            query.seat,
            int(query.only_errors),
            int(query.models_only),
            query.limit,
        ),
    ).fetchall()
    return [_call_record(row) for row in rows]


def _call_record(row: sqlite3.Row) -> LlmCall:
    if row["ts"] is None:
        raise StoreError("旧调用日志缺少原调用 ts，不能重建时间顺序")
    response = None
    if row["response_json"] is not None:
        response = _JSON.validate_json(row["response_json"])
    return LlmCall(
        id=row["id"],
        game_id=row["game_id"],
        turn_id=row["turn_id"],
        seat=row["seat"],
        agent_id=row["agent_id"],
        request=_JSON.validate_json(row["request_json"]),
        response=response,
        input_tokens=row["input_tokens"],
        output_tokens=row["output_tokens"],
        cost_usd=row["cost_usd"],
        latency_ms=row["latency_ms"],
        error=row["error"],
        ts=row["ts"],
    )
