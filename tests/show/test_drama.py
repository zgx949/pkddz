"""Sidecar timing and privacy regressions leave the canonical bytes alone."""

import json

import pytest
from tests.show.timeline_fixtures import FakeProvider, game, seats

from pkddz.engine import ActionPlayed, Budget, Seat, build_observation, fold
from pkddz.show import compile_timeline, drama_cues
from pkddz.show.drama import clean_drama_text

NAMES = ("傲娇俏皮", "TVB御姐", "安逸川妹")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("]接招[", "接招"),
        ("[[laughs]]接招", "接招"),
        ("[bad\ntag]莫慌", "莫慌"),
        ("本地策略出牌", ""),
        ("[happy]本地策略出牌", ""),
        ("本地策略过牌", ""),
        (None, ""),
    ],
)
def test_clean_drama_labels_and_placeholder(text, expected):
    assert clean_drama_text(text, 30) == expected
    assert clean_drama_text("字" * 80, 40) == "字" * 40


async def test_sidecar_tracks_speech_and_leaves_canonical_untouched():
    events = game()
    action = events[3]
    assert isinstance(action, ActionPlayed)
    payload = action.payload.model_copy(
        update={
            "taunt": "[laughs]接得住吗",
            "reason": "[thoughtful]先骗对手交一张大牌",
        }
    )
    events[3] = action.model_copy(update={"payload": payload})
    timeline = await compile_timeline(events, seats(), FakeProvider([]))
    original = timeline.model_dump_json()
    cues = drama_cues(events, timeline, NAMES, mapping=(2, 0, 1), offset_ms=900)
    cue = cues[0]
    subtitle = next(
        item
        for item in timeline.clips
        if item.track == "subtitle" and item.event_seq == action.seq
    )
    assert cue.seat == 2 and cue.persona_name == NAMES[2]
    assert cue.start_ms == subtitle.start_ms + 900
    assert cue.duration_ms == subtitle.duration_ms
    assert cue.taunt == "接得住吗" and cue.reason == "先骗对手交一张大牌"
    assert timeline.model_dump_json() == original
    for seat in Seat:
        observation = build_observation(
            fold(events),
            seat,
            budget=Budget(
                time_left_ms=100,
                queries_left=1,
                submits_left=1,
            ),
        )
        public = json.dumps(observation, ensure_ascii=False)
        assert cue.reason not in public and cue.taunt not in public
        assert "reason" not in public and "emotion" not in public


async def test_no_empty_sidecar_for_missing_fields():
    events = game()
    cleared = [_clear(event) for event in events]
    timeline = await compile_timeline(cleared, seats(), FakeProvider([]))
    assert drama_cues(cleared, timeline, NAMES) == ()


def _clear(event):
    if isinstance(event, ActionPlayed):
        return event.model_copy(
            update={
                "payload": event.payload.model_copy(
                    update={"taunt": "[happy]本地策略出牌", "reason": None},
                )
            }
        )
    return event
