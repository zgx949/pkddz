"""store 层的持久化输入结构；只承载 JSON，不依赖 engine 模型。"""

from datetime import datetime, timedelta
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StrictInt, field_validator

type JsonObject = dict[str, JsonValue]
type Status = Literal[
    "CREATED", "DEALT", "PLAYING", "SUSPENDED", "FINISHED", "FORFEITED"
]
type NonNegative = Annotated[StrictInt, Field(ge=0)]
type SeatNumber = Annotated[StrictInt, Field(ge=0, le=2)]


class StoreError(ValueError):
    """持久化输入、事件序号或导出资料不满足约束。"""


class SchemaVersionError(StoreError):
    """数据库版本超过当前程序所认识的版本。"""


def utc_timestamp(value: str) -> datetime:
    """验证并解析调用方提供的 ISO-8601 UTC 时间；失败抛 ValueError。"""
    timestamp = datetime.fromisoformat(value)
    if "T" not in value or timestamp.utcoffset() != timedelta(0):
        raise ValueError("时间必须是 ISO-8601 UTC")
    return timestamp


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class StoredEvent(_Model):
    """05 §2 的事件信封；payload 原样保存，语义由上层 Event/fold 校验。"""

    game_id: str
    seq: NonNegative
    type: str
    ts: str
    game_clock_ms: NonNegative
    payload: JsonObject

    @field_validator("ts")
    @classmethod
    def validate_timestamp(cls, value: str) -> str:
        """验证 UTC 但保留原始时间文本以支持无损重放。"""
        utc_timestamp(value)
        return value


class ActionRequest(_Model):
    """与事件同事务落盘的 request_id 及首次响应；重复键由 SQLite 拒绝。"""

    request_id: str
    response: JsonObject


class GameCache(_Model):
    """03 §8 games 的派生状态缓存；不代替事件事实或执行判罚。"""

    status: Status = "CREATED"
    result: JsonObject | None = None
    started_at: str | None = None
    finished_at: str | None = None


class GameRecord(GameCache):
    """03 §8 的建局元数据与缓存；seat_map 使用 05 的字符串座位键。"""

    id: str
    track_id: str
    deal_id: str
    perm_idx: Annotated[StrictInt, Field(ge=0, le=5)]
    seat_map: dict[str, str]

    @field_validator("seat_map")
    @classmethod
    def validate_seats(cls, value: dict[str, str]) -> dict[str, str]:
        """要求且只允许 0/1/2 三个座位。"""
        if set(value) != {"0", "1", "2"}:
            raise ValueError("seat_map 必须包含且仅包含三个座位")
        return value


class LlmCall(_Model):
    """03 §8 调用日志；ts 是调用方注入的原调用 UTC 时刻，不读取时钟。"""

    id: Annotated[StrictInt, Field(ge=1)] | None = None
    game_id: str
    turn_id: NonNegative
    seat: SeatNumber
    agent_id: str
    request: JsonValue
    response: JsonValue
    input_tokens: NonNegative
    output_tokens: NonNegative
    cost_usd: Annotated[float, Field(ge=0)]
    latency_ms: NonNegative
    error: str | None
    ts: str

    @field_validator("ts")
    @classmethod
    def validate_timestamp(cls, value: str) -> str:
        """拒绝缺失、无时区或非 UTC 的调用时间。"""
        utc_timestamp(value)
        return value
