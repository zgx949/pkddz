"""按事件演出起点生成连续覆盖的 05 v0.4 overlay 轨。"""

from collections.abc import Sequence
from dataclasses import dataclass

from pkddz.engine import Event
from pkddz.show.compile._models import Clip, OverlaySnapshot
from pkddz.show.compile._render import clip
from pkddz.show.compile._snapshot import snapshot_payload


@dataclass(frozen=True)
class SnapshotPoint:
    """一个事件完成折叠后生效的绝对演出时间与完整牌桌值。"""

    event: Event
    start_ms: int
    value: OverlaySnapshot


def overlay_clips(points: Sequence[SnapshotPoint], duration: int) -> tuple[Clip, ...]:
    """覆盖 [0,duration]，同一时刻仅最新事件状态生效。

    零时间的连续事实没有可呈现的中间区间，按 seq 最后一个确定该时刻。
    末端的新事实可保留零时长末段，由最终端点规则唯一命中。
    """
    by_time: dict[int, SnapshotPoint] = {}
    by_time[0] = points[0]
    for point in points[1:]:
        by_time[point.start_ms] = point
    ordered = tuple(sorted(by_time.items()))
    return tuple(_interval(ordered, index, duration) for index in range(len(ordered)))


def _interval(
    points: tuple[tuple[int, SnapshotPoint], ...], index: int, duration: int
) -> Clip:
    start, point = points[index]
    end = duration
    if index + 1 < len(points):
        end = points[index + 1][0]
    result = clip(point.event, "overlay", end - start, snapshot_payload(point.value))
    return result.model_copy(update={"start_ms": start})
