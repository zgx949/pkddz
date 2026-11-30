"""show 层版本化双阶段compiler；play复用旧公开编译器，不复制出牌规则。"""

from collections.abc import Mapping

from pkddz.engine import Seat, bid_events, bid_observation, bid_reducer
from pkddz.show._models import SeatPresentation
from pkddz.show.showmatch_bid import compile_bid
from pkddz.show.showmatch_models import (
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
    best_effort_tts: bool = False,
) -> ShowmatchTimeline:
    """先验证实际前缀/桥，再渲染；Prepared未确认不输出play段。"""
    state = bid_reducer.fold_bid(facts.journal.records)
    if state.prepared is not None:
        bid_observation.verify_play(state, facts.game, facts.events)
    elif facts.game is not None or facts.events:
        raise ValueError("canonical缺少Prepared")
    bid = compile_bid(facts.journal)
    segments: tuple[object, ...] = (bid,)
    duration = bid.duration_ms
    if state.attached:
        mapping = state.engine_to_physical
        if mapping is None:
            raise ValueError("缺少已锁定映射")
        seats = tuple(
            _seat(
                index,
                state.header.roster[physical],
                (seat_voices or {}).get(physical, ""),
            )
            for index, physical in enumerate(mapping)
        )
        timeline = await compile_timeline(
            facts.events, seats, provider, best_effort_tts=best_effort_tts
        )
        play = PlaySegment(
            start_ms=duration,
            duration_ms=timeline.duration_ms,
            engine_to_physical=mapping,
            timeline=timeline,
        )
        duration += play.duration_ms
        segments = (bid, play)
    return ShowmatchTimeline.model_validate(
        {
            "game_id": state.header.game_id,
            "duration_ms": duration,
            "roster": state.header.roster,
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
