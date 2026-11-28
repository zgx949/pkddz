"""store 层 LLM 调用日志持久化，原调用时刻独立于进程重启保存。"""

import sqlite3
from collections.abc import Sequence
from datetime import datetime

from pydantic import JsonValue, TypeAdapter

from pkddz.store.db import transaction
from pkddz.store.models import LlmCall, StoreError, utc_timestamp
from pkddz.store.redact import validate_scalar_secrets
from pkddz.store.repo import encode_json

_JSON = TypeAdapter(JsonValue)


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
