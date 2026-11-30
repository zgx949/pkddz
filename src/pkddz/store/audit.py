"""store 审计记录读取：使用原始 UTC 时间稳定合并事件与调用，不定义 wire 包装。"""

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from pkddz.store.calls import read_llm_calls
from pkddz.store.models import JsonObject, LlmCall, utc_timestamp
from pkddz.store.repo import read_events


@dataclass(frozen=True)
class AuditRecord:
    """供导出组装的内部记录；data 中保留原 wire 字段，kind 不覆盖 type。"""

    kind: Literal["event", "llm_call"]
    timestamp: datetime
    data: JsonObject


def read_audit_records(
    connection: sqlite3.Connection, game_id: str
) -> list[AuditRecord]:
    """按原始时刻合并；同刻先事件 seq，再调用自增 ID，重启后顺序一致。"""
    records = [_event_record(event) for event in read_events(connection, game_id)]
    records.extend(_llm_record(call) for call in read_llm_calls(connection, game_id))
    return sorted(records, key=_timestamp)


def _event_record(event: JsonObject) -> AuditRecord:
    return AuditRecord("event", utc_timestamp(str(event["ts"])), event)


def _llm_record(call: LlmCall) -> AuditRecord:
    data: JsonObject = {
        "type": "llm_call",
        "turn_id": call.turn_id,
        "seat": call.seat,
        "request": call.request,
        "response": call.response,
        "usage": {
            "input_tokens": call.input_tokens,
            "output_tokens": call.output_tokens,
        },
        "cost_usd": _visible_cost(call),
        "latency_ms": call.latency_ms,
        "error": call.error,
    }
    return AuditRecord("llm_call", utc_timestamp(call.ts), data)


def _visible_cost(call: LlmCall) -> float | None:
    if isinstance(call.response, dict):
        accounting = call.response.get("accounting")
        if (
            isinstance(accounting, dict)
            and accounting.get("reason") == "unpriced_gateway"
        ):
            return None
    return call.cost_usd


def _timestamp(record: AuditRecord) -> datetime:
    return record.timestamp
