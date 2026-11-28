"""按 Q020 track 判别校验时间轴 payload，不定义新的 wire 字段。"""

from math import isfinite
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StrictInt,
    field_validator,
    model_validator,
)

from pkddz.core import RANK_SYMBOLS
from pkddz.engine import GameStatus, WireMove

type Camera = Literal["wide", "top", "closeup_0", "closeup_1", "closeup_2"]
type Anim = Literal["idle", "think", "play_card", "smug", "shocked", "win", "lose"]
type Fx = Literal["bomb", "rocket", "plane", "spring", "alert_two", "alert_one"]
type Milliseconds = Annotated[StrictInt, Field(ge=0)]
type SeatIndex = Annotated[StrictInt, Field(ge=0, le=2)]


class _Payload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class _Camera(_Payload):
    preset: Camera
    transition_ms: Milliseconds


class _Animation(_Payload):
    anim: Anim


class _Audio(_Payload):
    src: str
    envelope: str


class _Subtitle(_Payload):
    seat: SeatIndex
    text: str


class _Effect(_Payload):
    fx: Fx


class _Empty(_Payload):
    pass


class _LastMove(_Payload):
    seat: SeatIndex
    move: WireMove

    @field_validator("move")
    @classmethod
    def non_pass(cls, value: WireMove) -> WireMove:
        if value.kind == "pass":
            raise ValueError("overlay.last_move 必须是非 PASS 动作")
        return value


class _Overlay(_Payload):
    status: GameStatus
    landlord_seat: SeatIndex
    turn_id: Milliseconds | None
    seat: SeatIndex | None
    hands: dict[str, str]
    cards_left: dict[str, Milliseconds]
    last_move: _LastMove | None
    scores: tuple[StrictInt, StrictInt, StrictInt]

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if set(self.hands) != {"0", "1", "2"} or set(self.cards_left) != {
            "0",
            "1",
            "2",
        }:
            raise ValueError("overlay 必须精确覆盖三座位")
        if (self.turn_id is None) != (self.seat is None):
            raise ValueError("turn_id 和 seat 必须同为空或非空")
        _active_fields(self)
        _hand_counts(self)
        return self


def _active_fields(value: _Overlay) -> None:
    if (
        value.status not in (GameStatus.PLAYING, GameStatus.SUSPENDED)
        and value.turn_id is not None
    ):
        raise ValueError("初始/终局必须清空当前回合")
    if value.status == GameStatus.SUSPENDED and value.turn_id is None:
        raise ValueError("暂停必须保留回合")
    if value.status not in (
        GameStatus.FINISHED,
        GameStatus.FORFEITED,
    ) and value.scores != (0, 0, 0):
        raise ValueError("非终局正式分必须为零")


def _hand_counts(value: _Overlay) -> None:
    for seat, hand in value.hands.items():
        ordered = "".join(sorted(hand, key=RANK_SYMBOLS.index))
        if hand != ordered or value.cards_left[seat] != len(hand):
            raise ValueError("规范手牌与剩余张数不一致")


def validate_payload(track: str, payload: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """拒绝未知字段/枚举和非有限数；仅 sfx 保留递归 JSON 对象。"""
    if not _finite(payload):
        raise ValueError("payload 数值必须有限")
    if track == "sfx":
        return payload
    kind = track.partition(":")[0]
    models: dict[str, type[_Payload]] = {
        "camera": _Camera,
        "anim": _Animation,
        "audio": _Audio,
        "subtitle": _Subtitle,
        "fx": _Effect,
        "pause": _Empty,
        "overlay": _Overlay,
    }
    return models[kind].model_validate(payload).model_dump(mode="json")


def _finite(value: JsonValue) -> bool:
    if isinstance(value, float):
        return isfinite(value)
    if isinstance(value, dict):
        return all(_finite(item) for item in value.values())
    if isinstance(value, list):
        return all(_finite(item) for item in value)
    return True
