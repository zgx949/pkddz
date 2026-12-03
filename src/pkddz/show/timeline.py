"""show 叶模块：将已冻结事件编译为与比赛时钟分离的确定性演出。"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from pkddz.engine import (
    ActionPlayed,
    Event,
    GameState,
    TurnResumed,
    TurnStarted,
    TurnSuspended,
    apply,
    fold,
)
from pkddz.show.compile._models import (
    Clip,
    Marker,
    SeatPresentation,
    Timeline,
    TimelineError,
)
from pkddz.show.compile._overlay import SnapshotPoint, overlay_clips
from pkddz.show.compile._plan import EventPlan, compress_think
from pkddz.show.compile._render import RenderInput, clip, render
from pkddz.show.compile._snapshot import snapshot
from pkddz.show.compile._speech import resolve_speech, speech_request
from pkddz.tts import TTSProvider


@dataclass(frozen=True)
class CompileRequest:
    """显式注入事件、角色、媒体边界和私有事件编辑。"""

    events: Sequence[Event]
    seats: Sequence[SeatPresentation]
    provider: TTSProvider
    plans: Mapping[int, EventPlan]
    rev: int = 1
    best_effort_tts: bool = False


async def compile_timeline(
    events: Sequence[Event],
    seats: Sequence[SeatPresentation],
    provider: TTSProvider,
    *,
    best_effort_tts: bool = False,
) -> Timeline:
    """从 seq=0 的事件前缀生成独立演出；错误事件在调用 TTS 前拒绝。

    只使用比赛时钟差计算思考，暂停墙钟不转为演出留白。
    座位配置必须与建局 seat_map 完全一致，失败抛 TimelineError/FoldError；
    媒体失败原样传播 TTSError，取消原样传播，不生成不完整的成功结果。
    """
    return await compile_request(
        CompileRequest(events, seats, provider, {}, best_effort_tts=best_effort_tts)
    )


async def compile_request(request: CompileRequest) -> Timeline:
    """编译基础或覆盖请求；仅供本包覆盖模块使用。"""
    request = replace(request, events=tuple(request.events), seats=tuple(request.seats))
    state = fold(request.events)
    seats = _validate_seats(state, request.seats)
    _validate_clocks(request.events)
    think = _think_durations(request.events)
    clips: list[Clip] = []
    markers: list[Marker] = []
    points: list[SnapshotPoint] = []
    cursor = 0
    current = None
    for event in request.events:
        previous = current
        current = apply(current, event)
        plan = request.plans.get(event.seq, EventPlan())
        cursor = _pause(clips, event, cursor, plan.before_ms, "before")
        points.append(SnapshotPoint(event, cursor, snapshot(current)))
        data = await _render_input(request, current, plan, think, previous)
        local = _ensure_camera(render(data), data)
        clips.extend(_position(local, cursor))
        markers.extend(_markers(plan, cursor))
        cursor += _duration(local)
        cursor = _pause(clips, event, cursor, plan.after_ms, "after")
    clips.extend(overlay_clips(points, cursor))
    return Timeline(
        game_id=state.created.game_id,
        rev=request.rev,
        duration_ms=cursor,
        seats=seats,
        clips=tuple(sorted(clips, key=_clip_order)),
        markers=tuple(markers),
    )


def _validate_seats(
    state: GameState, seats: Sequence[SeatPresentation]
) -> tuple[SeatPresentation, ...]:
    ordered = tuple(sorted(seats, key=lambda item: item.seat))
    if tuple(int(item.seat) for item in ordered) != (0, 1, 2):
        raise TimelineError("必须显式配置三个不同座位")
    actual = {str(item.seat.value): item.agent_id for item in ordered}
    if actual != state.created.payload.seat_map:
        raise TimelineError("演出选手配置与事件 seat_map 不符")
    return tuple(item.model_copy(deep=True) for item in ordered)


def _validate_clocks(events: Sequence[Event]) -> None:
    previous = events[0].game_clock_ms
    suspended = False
    for event in events:
        clock = event.game_clock_ms
        if clock < previous or (suspended and clock != previous):
            raise TimelineError("比赛时钟倒退或暂停期间推进")
        if isinstance(event, TurnSuspended):
            suspended = True
        if isinstance(event, TurnResumed):
            suspended = False
        previous = clock


def _think_durations(events: Sequence[Event]) -> Mapping[int, int]:
    durations: dict[int, int] = {}
    started: TurnStarted | None = None
    for event in events:
        if isinstance(event, TurnStarted):
            started = event
        if started is not None:
            durations[started.seq] = compress_think(
                event.game_clock_ms - started.game_clock_ms
            )
        if isinstance(event, ActionPlayed):
            started = None
    return durations


async def _render_input(
    request: CompileRequest,
    state: GameState,
    plan: EventPlan,
    think: Mapping[int, int],
    previous: GameState | None,
) -> RenderInput:
    event = state.events[-1]
    speech = None
    remaining = None
    text = ""
    if isinstance(event, ActionPlayed):
        presentation = _presentation(request.seats, int(event.payload.seat))
        spoken_event = _with_taunt(event, plan)
        if state.hands is not None:
            remaining = len(state.hands[event.payload.seat])
        before = None
        if previous is not None and previous.hands is not None:
            before = len(previous.hands[event.payload.seat])
        spoken = speech_request(
            spoken_event,
            request.provider,
            presentation.voice,
            prev_hand_count=before,
            next_hand_count=remaining,
        )
        text = spoken.text
        speech = await resolve_speech(
            spoken_event,
            request.provider,
            presentation.voice,
            request=spoken,
            best_effort_tts=request.best_effort_tts,
        )
    return RenderInput(event, plan, think.get(event.seq, 0), speech, remaining, text)


def _presentation(seats: Sequence[SeatPresentation], seat: int) -> SeatPresentation:
    return next(item for item in seats if item.seat == seat)


def _with_taunt(event: ActionPlayed, plan: EventPlan) -> ActionPlayed:
    if plan.taunt is None:
        return event
    payload = event.payload.model_copy(update={"taunt": plan.taunt})
    return event.model_copy(update={"payload": payload})


def _position(clips: tuple[Clip, ...], cursor: int) -> tuple[Clip, ...]:
    return tuple(
        item.model_copy(update={"start_ms": item.start_ms + cursor}, deep=True)
        for item in clips
    )


def _duration(clips: tuple[Clip, ...]) -> int:
    return max((item.start_ms + item.duration_ms for item in clips), default=0)


def _pause(
    clips: list[Clip], event: Event, cursor: int, duration: int, position: str
) -> int:
    if duration:
        pause = clip(event, "pause", duration, {})
        clips.append(
            pause.model_copy(
                update={"start_ms": cursor, "id": f"e{event.seq}:pause:{position}"}
            )
        )
    return cursor + duration


def _ensure_camera(clips: tuple[Clip, ...], data: RenderInput) -> tuple[Clip, ...]:
    if data.plan.camera is None or any(item.track == "camera" for item in clips):
        return clips
    return (
        *clips,
        clip(
            data.event,
            "camera",
            _duration(clips),
            {"preset": data.plan.camera, "transition_ms": 300},
        ),
    )


def _markers(plan: EventPlan, cursor: int) -> tuple[Marker, ...]:
    return tuple(Marker(t_ms=cursor, label=label) for label in plan.labels)


def _clip_order(item: Clip) -> tuple[int, int, str]:
    return item.start_ms, item.event_seq, item.track
