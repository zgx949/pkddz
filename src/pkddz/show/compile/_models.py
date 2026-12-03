"""show 内部时间轴值与 05 v0.4 已冻结的牌桌快照。"""

from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StrictInt,
    ValidationInfo,
    field_validator,
)

from pkddz.engine import Seat, WireMove
from pkddz.show.compile._payloads import Milliseconds, validate_payload

type Track = Literal[
    "camera",
    "anim:0",
    "anim:1",
    "anim:2",
    "fx",
    "overlay",
    "subtitle",
    "audio:0",
    "audio:1",
    "audio:2",
    "sfx",
    "pause",
]


class TimelineError(ValueError):
    """输入事件、座位配置或导演覆盖不满足时间轴要求。"""


class ValueModel(BaseModel):
    """拒绝未知字段的内部值模型，序列化返回独立 JSON 容器。"""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class SeatPresentation(ValueModel):
    """调用边界显式提供的角色配置；不选择真实素材或模型。"""

    seat: Seat
    agent_id: str
    display_name: str
    character: str
    voice: str

    @field_validator("seat", mode="before")
    @classmethod
    def strict_seat(cls, value: object) -> Seat:
        """保留 Seat 枚举，拒绝布尔、字符串或浮点数冒充整数。"""
        if isinstance(value, Seat):
            return value
        if type(value) is not int:
            raise ValueError("seat 必须为整数")
        return Seat(value)


class Clip(ValueModel):
    """05 §5 六字段片段；payload 是本次编译独立创建的 JSON 容器。"""

    id: Annotated[str, Field(min_length=1)]
    event_seq: Milliseconds
    track: Track
    start_ms: Milliseconds
    duration_ms: Milliseconds
    payload: dict[str, JsonValue]

    @field_validator("payload")
    @classmethod
    def validate_track_payload(
        cls, value: dict[str, JsonValue], info: ValidationInfo
    ) -> dict[str, JsonValue]:
        """按已校验 track 严格判别 Q020 的 payload。"""
        track = info.data.get("track")
        if track is None:
            raise ValueError("payload 需要合法 track")
        return validate_payload(track, value)


class Marker(ValueModel):
    """时间轴上的绝对整数毫秒标记。"""

    t_ms: Milliseconds
    label: str
    kind: Literal["highlight"] = "highlight"


class Timeline(ValueModel):
    """可独立导出为 05 §5 JSON 的基础或覆盖后时间轴。"""

    game_id: Annotated[str, Field(min_length=1)]
    rev: Annotated[StrictInt, Field(ge=1)]
    duration_ms: Milliseconds
    seats: Annotated[tuple[SeatPresentation, ...], Field(min_length=3, max_length=3)]
    clips: Annotated[tuple[Clip, ...], Field(min_length=1)]
    markers: tuple[Marker, ...]

    @field_validator("seats")
    @classmethod
    def complete_seats(
        cls, value: tuple[SeatPresentation, ...]
    ) -> tuple[SeatPresentation, ...]:
        """拒绝缺座/重复座位。"""
        if {seat.seat for seat in value} != {Seat(0), Seat(1), Seat(2)}:
            raise ValueError("Timeline 必须精确覆盖三座位")
        return value

    @field_validator("clips")
    @classmethod
    def complete_overlay(
        cls, value: tuple[Clip, ...], info: ValidationInfo
    ) -> tuple[Clip, ...]:
        """快照必须覆盖全轴，不能输出缺少初始桌面的时间轴。"""
        duration = info.data.get("duration_ms")
        if duration is None:
            raise ValueError("片段需要有效时间轴时长")
        if any(item.start_ms + item.duration_ms > duration for item in value):
            raise ValueError("片段不能超出时间轴")
        _validate_intervals(value, duration)
        return value


def _validate_intervals(clips: tuple[Clip, ...], duration: int) -> None:
    overlay = tuple(item for item in clips if item.track == "overlay")
    if not overlay or (duration == 0 and len(overlay) != 1):
        raise ValueError("必须保留初始 overlay 快照")
    cursor = 0
    previous = -1
    for item in overlay:
        if item.start_ms != cursor or item.start_ms <= previous:
            raise ValueError("overlay 必须从0严格递增、连续且不重叠")
        previous = item.start_ms
        cursor = item.start_ms + item.duration_ms
    if cursor != duration:
        raise ValueError("overlay 必须覆盖至最终端点")


@dataclass(frozen=True)
class OverlaySnapshot:
    """05 v0.4 八字段快照的内部不可变表示。"""

    hands: tuple[str, ...]
    cards_left: tuple[int, ...]
    last_move: tuple[Seat, WireMove] | None
    scores: tuple[int, int, int]
    turn_id: int | None
    seat: int | None
    status: str
