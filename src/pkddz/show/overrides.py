"""从冻结的六种导演覆盖操作重编译演出，保留原事件和台词事实。"""

from collections.abc import Sequence

from pkddz.engine import ActionPlayed, Event, TurnStarted
from pkddz.show.compile._models import SeatPresentation, Timeline, TimelineError
from pkddz.show.compile._plan import Overrides, TauntEdit, ThinkEdit, event_plans
from pkddz.show.timeline import CompileRequest, compile_request
from pkddz.tts import TTSProvider


async def apply_overrides(  # noqa: PLR0913 -- compatible opt-in live failure policy
    events: Sequence[Event],
    seats: Sequence[SeatPresentation],
    provider: TTSProvider,
    overrides: Overrides,
    *,
    expected_base_rev: int = 1,
    best_effort_tts: bool = False,
) -> Timeline:
    """从原事件和完整覆盖重编译，返回 rev=base_rev+1 的独立结果。

    错误目标/过期 base_rev 先拒绝再合成语音；相同覆盖重放不会累加。
    同一赋值操作最后一项生效，留白累加，标记保留文件顺序。
    expected_base_rev 是调用者核验的当前发布代次，默认仅接受 base_rev=1。
    非法代次、版本不符或目标不合法时抛出 TimelineError。
    """
    if type(expected_base_rev) is not int or expected_base_rev < 1:
        raise TimelineError("expected_base_rev 必须为大于等于 1 的整数")
    if overrides.base_rev != expected_base_rev:
        raise TimelineError("覆盖的 base_rev 与 expected_base_rev 不符")
    _validate_targets(events, overrides)
    plans = event_plans(overrides.edits)
    request = CompileRequest(
        events, seats, provider, plans, overrides.base_rev + 1, best_effort_tts
    )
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
