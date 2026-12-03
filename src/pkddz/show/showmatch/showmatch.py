"""show 层版本化双阶段compiler；play复用旧公开编译器，不复制出牌规则。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from pkddz.engine import Seat, bid_events, bid_observation, bid_reducer
from pkddz.show.compile._models import SeatPresentation
from pkddz.show.showmatch.showmatch_bid import compile_bid
from pkddz.show.showmatch.showmatch_models import (
    PlaySegment,
    ShowmatchCompileInput,
    ShowmatchTimeline,
)
from pkddz.show.timeline import compile_timeline
from pkddz.tts import TTSProvider


async def compile_showmatch_timeline(
    facts: ShowmatchCompileInput,
    provider: TTSProvider,
    *,
    seat_voices: Mapping[int, str] | None = None,
    seat_presentations: Sequence[SeatPresentation] | None = None,
    best_effort_tts: bool = False,
) -> ShowmatchTimeline:
    """先验证实际前缀/桥，再渲染；Prepared未确认不输出play段。"""
    state = bid_reducer.fold_bid(facts.journal.records)
    if state.prepared is not None:
        bid_observation.verify_play(state, facts.game, facts.events)
    elif facts.game is not None or facts.events:
        raise ValueError("canonical缺少Prepared")
    presentations = _presentations(state.header.roster, seat_voices, seat_presentations)
    bid = compile_bid(facts.journal)
    segments: tuple[object, ...] = (bid,)
    duration = bid.duration_ms
    if state.attached:
        play = await _compile_play(
            facts,
            PlayPosition(state.engine_to_physical, duration),
            presentations,
            provider,
            best_effort_tts=best_effort_tts,
        )
        duration += play.duration_ms
        segments = (bid, play)
    return ShowmatchTimeline.model_validate(
        {
            "game_id": state.header.game_id,
            "duration_ms": duration,
            "roster": tuple(
                seat.model_copy(
                    update={"display_name": presentations[index].display_name}
                )
                for index, seat in enumerate(state.header.roster)
            ),
            "segments": segments,
        }
    )


def _seat(
    index: int, roster: bid_events.RosterSeat, voice: str = ""
) -> SeatPresentation:
    return SeatPresentation(
        seat=Seat(index),
        agent_id=roster.participant_id,
        display_name=roster.display_name,
        character="local",
        voice=voice,
    )


def _presentations(
    roster: Sequence[bid_events.RosterSeat],
    voices: Mapping[int, str] | None,
    selected: Sequence[SeatPresentation] | None,
) -> tuple[SeatPresentation, ...]:
    if selected is None:
        return tuple(
            _seat(index, seat, (voices or {}).get(index, ""))
            for index, seat in enumerate(roster)
        )
    ordered = tuple(sorted(selected, key=lambda seat: seat.seat))
    if len(ordered) != len(roster) or any(
        int(seat.seat) != index or seat.agent_id != roster[index].participant_id
        for index, seat in enumerate(ordered)
    ):
        raise ValueError("Presentation identity differs from physical roster")
    return ordered


async def _compile_play(
    facts: ShowmatchCompileInput,
    position: PlayPosition,
    presentations: tuple[SeatPresentation, ...],
    provider: TTSProvider,
    *,
    best_effort_tts: bool,
) -> PlaySegment:
    mapping = position.mapping
    if mapping is None:
        raise ValueError("缺少已锁定映射")
    seats = tuple(
        presentations[physical].model_copy(update={"seat": Seat(index)})
        for index, physical in enumerate(mapping)
    )
    timeline = await compile_timeline(
        facts.events, seats, provider, best_effort_tts=best_effort_tts
    )
    return PlaySegment(
        start_ms=position.start,
        duration_ms=timeline.duration_ms,
        engine_to_physical=mapping,
        timeline=timeline,
    )


@dataclass(frozen=True)
class PlayPosition:
    """Trusted play position, separate from any presentation configuration."""

    mapping: tuple[int, int, int] | None
    start: int
