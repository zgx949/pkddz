"""show 内部时间轴值与 05 v0.4 已冻结的牌桌快照。"""

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, JsonValue

from pkddz.engine import Seat, WireMove

type Camera = Literal["wide", "top", "closeup_0", "closeup_1", "closeup_2"]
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


class Clip(ValueModel):
    """05 §5 六字段片段；payload 是本次编译独立创建的 JSON 容器。"""

    id: str
    event_seq: int
    track: Track
    start_ms: int
    duration_ms: int
    payload: dict[str, JsonValue]


class Marker(ValueModel):
    """时间轴上的绝对整数毫秒标记。"""

    t_ms: int
    label: str
    kind: str = "highlight"


class Timeline(ValueModel):
    """可独立导出为 05 §5 JSON 的基础或覆盖后时间轴。"""

    game_id: str
    rev: int
    duration_ms: int
    seats: tuple[SeatPresentation, ...]
    clips: tuple[Clip, ...]
    markers: tuple[Marker, ...] = ()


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
