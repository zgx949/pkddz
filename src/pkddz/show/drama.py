"""Spectator-only sidecar cues; frozen Timeline and Clip are untouched."""

from collections.abc import Sequence
from typing import Literal

from pydantic import Field

from pkddz.engine import ActionPlayed, Event
from pkddz.show.compile._models import Clip, Timeline, ValueModel
from pkddz.show.compile._speech_plan import clean_taunt
from pkddz.show.showmatch.showmatch_models import ShowmatchTimeline


class DramaCue(ValueModel):
    """Physical seat plus confirmed speech timing, never model context."""

    seq: int = Field(ge=0)
    seat: Literal[0, 1, 2]
    persona_name: str
    start_ms: int = Field(ge=0)
    duration_ms: int = Field(ge=0)
    move_text: str
    taunt: str
    reason: str
    emotion: Literal["neutral", "thinking", "smug", "shocked", "happy", "sad", "angry"]
    is_thinking: bool = False


def clean_drama_text(text: str | None, limit: int) -> str:
    """Reuse speech's terminating bracket filter and drop historical filler."""
    cleaned = " ".join(clean_taunt(text).split())
    if cleaned in {"本地策略出牌", "本地策略", "本地策略不出", "本地策略过牌"}:
        return ""
    return cleaned[:limit]


def drama_cues(
    events: Sequence[Event],
    timeline: Timeline,
    names: Sequence[str],
    *,
    mapping: Sequence[int] = (0, 1, 2),
    offset_ms: int = 0,
) -> tuple[DramaCue, ...]:
    """Match by seq, then use actual subtitle/audio interval, including edits."""
    speech = {
        clip.event_seq: clip for clip in timeline.clips if clip.track == "subtitle"
    }
    cues = (_action_cue(event, speech, names, mapping, offset_ms) for event in events)
    return tuple(cue for cue in cues if cue is not None)


def _action_cue(
    event: Event,
    speech: dict[int, Clip],
    names: Sequence[str],
    mapping: Sequence[int],
    offset: int,
) -> DramaCue | None:
    if not isinstance(event, ActionPlayed) or event.seq not in speech:
        return None
    payload = event.payload
    taunt = clean_drama_text(payload.taunt, 30)
    reason = clean_drama_text(payload.reason, 40)
    if not taunt and not reason:
        return None
    clip = speech[event.seq]
    seat = mapping[int(payload.seat)]
    return DramaCue.model_validate(
        {
            "seq": event.seq,
            "seat": seat,
            "persona_name": names[seat],
            "start_ms": offset + clip.start_ms,
            "duration_ms": clip.duration_ms,
            "move_text": payload.move.text,
            "taunt": taunt,
            "reason": reason,
            "emotion": payload.emotion or "neutral",
            "is_thinking": False,
        }
    )


def showmatch_drama_cues(
    events: Sequence[Event],
    timeline: ShowmatchTimeline | None,
    names: Sequence[str],
) -> tuple[DramaCue, ...]:
    """The locked physical mapping and global segment offset stay explicit."""
    if timeline is None:
        return ()
    for segment in timeline.segments:
        if segment.kind == "play":
            return drama_cues(
                events,
                segment.timeline,
                names,
                mapping=segment.engine_to_physical,
                offset_ms=segment.start_ms,
            )
    return ()
