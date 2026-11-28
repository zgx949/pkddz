"""从冻结的六种导演覆盖操作重编译演出，保留原事件和台词事实。"""

from collections.abc import Sequence

from pkddz.engine import ActionPlayed, Event, TurnStarted
from pkddz.show._models import SeatPresentation, TimelineError
from pkddz.show._plan import Overrides, TauntEdit, ThinkEdit, event_plans
from pkddz.show.timeline import Compilation, CompileRequest, compile_request
from pkddz.tts import TTSProvider


async def apply_overrides(
    events: Sequence[Event],
    seats: Sequence[SeatPresentation],
    provider: TTSProvider,
    overrides: Overrides,
) -> Compilation:
    """在 rev=1 基础事件上应用一次覆盖文件，返回 rev=2 的独立结果。

    错误目标/过期 base_rev 先拒绝再合成语音；相同覆盖重放不会累加。
    同一赋值操作最后一项生效，留白累加，标记保留文件顺序。
    """
    if overrides.base_rev != 1:
        raise TimelineError("覆盖的 base_rev 与基础时间轴 rev=1 不符")
    _validate_targets(events, overrides)
    plans = event_plans(overrides.edits)
    request = CompileRequest(events, seats, provider, plans, overrides.base_rev + 1)
    return await compile_request(request)


def _validate_targets(events: Sequence[Event], overrides: Overrides) -> None:
    by_seq = {event.seq: event for event in events}
    for edit in overrides.edits:
        event = by_seq.get(edit.event_seq)
        if event is None:
            raise TimelineError("覆盖 event_seq 不存在")
        if isinstance(edit, TauntEdit) and not isinstance(event, ActionPlayed):
            raise TimelineError("set_taunt 只能编辑 ActionPlayed")
        if isinstance(edit, ThinkEdit) and not isinstance(event, TurnStarted):
            raise TimelineError("set_think_ms 只能编辑 TurnStarted")
