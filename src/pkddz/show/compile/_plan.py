"""将冻结的六种导演编辑解析为私有编译参数，不修改事件。"""

from collections.abc import Mapping, Sequence
from math import floor, log1p
from typing import Annotated, Literal

from pydantic import Field, StrictBool, StrictFloat, StrictInt

from pkddz.show.compile._models import TimelineError, ValueModel
from pkddz.show.compile._payloads import Camera

MIN_THINK_MS = 800
MAX_THINK_MS = 3000
MS_PER_SECOND = 1000
type Milliseconds = Annotated[StrictInt, Field(ge=0)]


class CameraEdit(ValueModel):
    """替换一个事件的镜头。"""

    event_seq: Milliseconds
    op: Literal["set_camera"]
    preset: Camera


class TauntEdit(ValueModel):
    """替换演出台词，不覆盖 ActionPlayed 事实。"""

    event_seq: Milliseconds
    op: Literal["set_taunt"]
    text: str


class PauseEdit(ValueModel):
    """在事件片段前或后插入解说留白。"""

    event_seq: Milliseconds
    op: Literal["insert_pause"]
    after: StrictBool
    duration_ms: Milliseconds


class SlowmoEdit(ValueModel):
    """只重定时视觉，媒体仍按真实时长播放。"""

    event_seq: Milliseconds
    op: Literal["slowmo"]
    rate: Annotated[StrictFloat, Field(gt=0, le=1)]


class ThinkEdit(ValueModel):
    """替换 TurnStarted 的演出思考时长。"""

    event_seq: Milliseconds
    op: Literal["set_think_ms"]
    duration_ms: Milliseconds


class MarkerEdit(ValueModel):
    """在事件起点加精彩标记。"""

    event_seq: Milliseconds
    op: Literal["add_marker"]
    label: str


type Edit = Annotated[
    CameraEdit | TauntEdit | PauseEdit | SlowmoEdit | ThinkEdit | MarkerEdit,
    Field(discriminator="op"),
]


class Overrides(ValueModel):
    """05 §5 覆盖文件；不自动修改过期 base_rev。"""

    base_rev: Annotated[StrictInt, Field(ge=1)]
    edits: tuple[Edit, ...]


class EventPlan(ValueModel):
    """按文件顺序合并的事件编辑；重复赋值最后一个生效。"""

    camera: Camera | None = None
    taunt: str | None = None
    think_ms: int | None = None
    rate: float = 1.0
    before_ms: int = 0
    after_ms: int = 0
    labels: tuple[str, ...] = ()


def compress_think(real_ms: int) -> int:
    """用已授权的 ln(1+秒数) 压缩；四舍五入而非银行家舍入。"""
    if type(real_ms) is not int or real_ms < 0:
        raise TimelineError("思考比赛时长必须是非负整数毫秒")
    duration = floor(MS_PER_SECOND * log1p(real_ms / MS_PER_SECOND) + 0.5)
    return min(MAX_THINK_MS, max(MIN_THINK_MS, duration))


def event_plans(edits: Sequence[Edit]) -> Mapping[int, EventPlan]:
    """生成独立事件计划，不持有覆盖文件中的可变引用。"""
    plans: dict[int, EventPlan] = {}
    for edit in edits:
        previous = plans.get(edit.event_seq, EventPlan())
        plans[edit.event_seq] = _merge(previous, edit)
    return plans


def _merge(previous: EventPlan, edit: Edit) -> EventPlan:
    updates: dict[str, object] = {}
    if isinstance(edit, PauseEdit):
        key = "before_ms"
        if edit.after:
            key = "after_ms"
        updates[key] = getattr(previous, key) + edit.duration_ms
    elif isinstance(edit, MarkerEdit):
        updates["labels"] = (*previous.labels, edit.label)
    else:
        return _replace_value(previous, edit)
    return _updated(previous, updates)


def _replace_value(previous: EventPlan, edit: Edit) -> EventPlan:
    fields = {
        "set_camera": ("camera", "preset"),
        "set_taunt": ("taunt", "text"),
        "set_think_ms": ("think_ms", "duration_ms"),
        "slowmo": ("rate", "rate"),
    }
    target, source = fields[edit.op]
    return _updated(previous, {target: getattr(edit, source)})


def _updated(previous: EventPlan, updates: Mapping[str, object]) -> EventPlan:
    return previous.model_copy(update=dict(updates))
