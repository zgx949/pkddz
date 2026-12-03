"""构造一个事件的局部视觉与媒体片段，绝对定位由编译器负责。"""

from dataclasses import dataclass
from math import floor
from typing import cast

from pydantic import JsonValue

from pkddz.engine import (
    ActionPlayed,
    Dealt,
    Event,
    GameFinished,
    GameForfeited,
    TurnStarted,
)
from pkddz.show.compile._models import Clip, Track
from pkddz.show.compile._plan import EventPlan
from pkddz.show.compile._speech import SpeechCue

ACTION_MS = 600
CARD_FLIGHT_MS = 400
SPEECH_OFFSET_MS = 200
EFFECT_MS = 1500
TERMINAL_MS = 2000
TRANSITION_MS = 300
EFFECTS = {
    "bomb": "bomb",
    "rocket": "rocket",
    "plane": "plane",
    "plane_with_singles": "plane",
    "plane_with_pairs": "plane",
}


@dataclass(frozen=True)
class RenderInput:
    """一个事件的确定性编译输入，音频已经在 provider 边界解析。"""

    event: Event
    plan: EventPlan
    think_ms: int = 0
    speech: SpeechCue | None = None
    cards_left: int | None = None
    speech_text: str = ""


def clip(
    event: Event, track: Track, duration: int, payload: dict[str, JsonValue]
) -> Clip:
    """生成稳定 event_seq+track 键的局部片段。"""
    return Clip(
        id=f"e{event.seq}:{track}",
        event_seq=event.seq,
        track=track,
        start_ms=0,
        duration_ms=duration,
        payload=payload,
    )


def render(data: RenderInput) -> tuple[Clip, ...]:
    """输出相对事件起点的片段，不读 ts 或真实时钟。"""
    handlers = {
        TurnStarted: _thinking,
        ActionPlayed: _action,
        GameFinished: _terminal,
        GameForfeited: _terminal,
        Dealt: _deal,
    }
    handler = handlers.get(type(data.event))
    if handler is None:
        return ()
    return handler(data)


def _deal(data: RenderInput) -> tuple[Clip, ...]:
    return (_camera(data, 0, "top"),)


def _scaled(duration: int, plan: EventPlan) -> int:
    return floor(duration / plan.rate + 0.5)


def _camera(data: RenderInput, duration: int, preset: str) -> Clip:
    if data.plan.camera is not None:
        preset = data.plan.camera
    return clip(
        data.event,
        "camera",
        duration,
        {"preset": preset, "transition_ms": TRANSITION_MS},
    )


def _thinking(data: RenderInput) -> tuple[Clip, ...]:
    event = data.event
    if not isinstance(event, TurnStarted):
        return ()
    duration = data.think_ms
    if data.plan.think_ms is not None:
        duration = data.plan.think_ms
    duration = _scaled(duration, data.plan)
    seat = event.payload.seat
    return (
        clip(event, cast(Track, f"anim:{seat}"), duration, {"anim": "think"}),
        _camera(data, duration, f"closeup_{seat}"),
    )


def _action(data: RenderInput) -> tuple[Clip, ...]:
    event = data.event
    if not isinstance(event, ActionPlayed):
        return ()
    seat = event.payload.seat
    animation = "play_card"
    if event.payload.move.kind == "pass":
        animation = "idle"
    visual_ms = _scaled(ACTION_MS + CARD_FLIGHT_MS, data.plan)
    clips = [
        clip(
            event,
            cast(Track, f"anim:{seat}"),
            _scaled(ACTION_MS, data.plan),
            {"anim": animation},
        )
    ]
    clips.extend(_media(data))
    clips.extend(_effects(data))
    duration = max(visual_ms, _end(clips))
    clips.extend(_emotion(data, duration))
    clips.append(_camera(data, duration, f"closeup_{seat}"))
    return tuple(clips)


def _emotion(data: RenderInput, duration: int) -> tuple[Clip, ...]:
    event = data.event
    if not isinstance(event, ActionPlayed):
        return ()
    if event.payload.emotion not in ("smug", "shocked"):
        return ()
    offset = _scaled(ACTION_MS, data.plan)
    expression = clip(
        event,
        cast(Track, f"anim:{event.payload.seat}"),
        duration - offset,
        {"anim": event.payload.emotion},
    )
    return (
        expression.model_copy(
            update={"start_ms": offset, "id": f"{expression.id}:emotion"}
        ),
    )


def _media(data: RenderInput) -> tuple[Clip, ...]:
    event = data.event
    speech = data.speech
    if not isinstance(event, ActionPlayed):
        return ()
    offset = _scaled(SPEECH_OFFSET_MS, data.plan)
    if speech is None:
        subtitle = clip(
            event,
            "subtitle",
            _scaled(ACTION_MS, data.plan),
            {"seat": int(event.payload.seat), "text": data.speech_text},
        )
        return (subtitle.model_copy(update={"start_ms": offset}),)
    audio = clip(
        event,
        cast(Track, f"audio:{event.payload.seat}"),
        speech.audio.duration_ms,
        {"src": speech.source, "envelope": speech.envelope},
    )
    subtitle = clip(
        event,
        "subtitle",
        speech.audio.duration_ms,
        {"seat": int(event.payload.seat), "text": speech.text},
    )
    return (
        audio.model_copy(update={"start_ms": offset}),
        subtitle.model_copy(update={"start_ms": offset}),
    )


def _effects(data: RenderInput) -> tuple[Clip, ...]:
    event = data.event
    if not isinstance(event, ActionPlayed):
        return ()
    effect = EFFECTS.get(event.payload.move.kind)
    if effect is None:
        alerts = {1: "alert_one", 2: "alert_two"}
        if data.cards_left is not None:
            effect = alerts.get(data.cards_left)
    if effect is None:
        return ()
    return (clip(event, "fx", _scaled(EFFECT_MS, data.plan), {"fx": effect}),)


def _terminal(data: RenderInput) -> tuple[Clip, ...]:
    event = data.event
    if not isinstance(event, (GameFinished, GameForfeited)):
        return ()
    duration = _scaled(TERMINAL_MS, data.plan)
    animations = tuple(_result_animation(event, seat, duration) for seat in range(3))
    clips = (*animations, _camera(data, duration, "wide"))
    if isinstance(event, GameFinished) and (
        event.payload.spring or event.payload.anti_spring
    ):
        return (*clips, clip(event, "fx", duration, {"fx": "spring"}))
    return clips


def _result_animation(
    event: GameFinished | GameForfeited, seat: int, duration: int
) -> Clip:
    winner = (seat == 0) == (event.payload.winner_side == "landlord")
    animation = "lose"
    if winner:
        animation = "win"
    return clip(event, cast(Track, f"anim:{seat}"), duration, {"anim": animation})


def _end(clips: list[Clip]) -> int:
    return max(item.start_ms + item.duration_ms for item in clips)
