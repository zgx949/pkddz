import pytest
from pydantic import ValidationError
from test_timeline import assert_media, event_hash
from timeline_fixtures import FakeProvider, find, game, seats

from pkddz.show._models import TimelineError
from pkddz.show._plan import Overrides
from pkddz.show.overrides import apply_overrides
from pkddz.show.timeline import compile_timeline


def edits(*items, base_rev=1):
    return Overrides.model_validate({"base_rev": base_rev, "edits": items})


async def test_six_operations_independent_absolute_expectations():
    events = game()
    before = event_hash(events)
    provider = FakeProvider([])
    overrides = edits(
        {"event_seq": 2, "op": "set_think_ms", "duration_ms": 2500},
        {"event_seq": 3, "op": "set_camera", "preset": "top"},
        {"event_seq": 3, "op": "set_taunt", "text": "新台词"},
        {"event_seq": 3, "op": "slowmo", "rate": 0.5},
        {"event_seq": 3, "op": "insert_pause", "after": True, "duration_ms": 4000},
        {"event_seq": 3, "op": "add_marker", "label": "神来之笔"},
    )
    result = await apply_overrides(events, seats(), provider, overrides)
    timeline = result.timeline
    # think=2500; speech=400+3301 => event 3 ends 6201; pause ends 10201.
    assert timeline.rev == 2
    assert timeline.duration_ms == 21999
    assert find(timeline, 3, "anim:0").duration_ms == 1200
    assert find(timeline, 3, "camera").payload == {
        "preset": "top",
        "transition_ms": 300,
    }
    assert find(timeline, 3, "camera").duration_ms == 3701
    audio = find(timeline, 3, "audio:0")
    assert (audio.start_ms, audio.duration_ms) == (2900, 3301)
    assert find(timeline, 3, "subtitle").payload == {"seat": 0, "text": "新台词"}
    pause = find(timeline, 3, "pause")
    assert (pause.start_ms, pause.duration_ms) == (6201, 4000)
    assert find(timeline, 4, "anim:1").start_ms == 10201
    assert timeline.markers[0].model_dump() == {
        "t_ms": 2500,
        "label": "神来之笔",
        "kind": "highlight",
    }
    assert provider.calls[0] == ("新台词", "v0")
    assert event_hash(events) == before
    assert_media(timeline)


async def test_assignment_last_wins_pauses_add_and_both_sides_have_distinct_ids():
    overrides = edits(
        {"event_seq": 2, "op": "set_think_ms", "duration_ms": 1111},
        {"event_seq": 2, "op": "set_think_ms", "duration_ms": 7},
        {"event_seq": 3, "op": "insert_pause", "after": False, "duration_ms": 13},
        {"event_seq": 3, "op": "insert_pause", "after": False, "duration_ms": 17},
        {"event_seq": 3, "op": "insert_pause", "after": True, "duration_ms": 19},
        {"event_seq": 3, "op": "set_camera", "preset": "wide"},
        {"event_seq": 3, "op": "set_camera", "preset": "top"},
    )
    timeline = (
        await apply_overrides(game(), seats(), FakeProvider([]), overrides)
    ).timeline
    pauses = [item for item in timeline.clips if item.track == "pause"]
    assert [(item.start_ms, item.duration_ms) for item in pauses] == [
        (7, 30),
        (1037, 19),
    ]
    assert [item.id for item in pauses] == ["e3:pause:before", "e3:pause:after"]
    assert find(timeline, 3, "audio:0").start_ms == 237
    assert find(timeline, 4, "anim:1").start_ms == 1056
    assert timeline.duration_ms == 12854


async def test_slowmo_stretches_visuals_but_does_not_change_pcm_duration():
    overrides = edits({"event_seq": 3, "op": "slowmo", "rate": 0.3})
    timeline = (
        await apply_overrides(game(), seats(), FakeProvider([]), overrides)
    ).timeline
    # 1000/0.3 rounds once to 3333; 200/0.3 rounds once to 667.
    assert find(timeline, 3, "anim:0").duration_ms == 2000
    assert find(timeline, 3, "audio:0").duration_ms == 41
    assert find(timeline, 3, "audio:0").start_ms == 1467
    assert find(timeline, 4, "anim:1").start_ms == 4133
    assert timeline.duration_ms == 15931
    assert_media(timeline)


async def test_empty_taunt_edit_uses_system_announcement_and_is_replayable():
    events = game()
    before = event_hash(events)
    overrides = edits({"event_seq": 3, "op": "set_taunt", "text": "  "})
    provider = FakeProvider([])
    first = await apply_overrides(events, seats(), provider, overrides)
    second = await apply_overrides(events, seats(), provider, overrides)
    base = await compile_timeline(events, seats(), provider)
    assert first == second
    assert first.timeline.clips == base.timeline.clips
    assert first.timeline.duration_ms == 13598
    assert find(first.timeline, 3, "subtitle").payload["text"] == "三"
    assert event_hash(events) == before


@pytest.mark.parametrize(
    "edit",
    [
        {"event_seq": 100, "op": "add_marker", "label": "missing"},
        {"event_seq": 2, "op": "set_taunt", "text": "wrong"},
        {"event_seq": 3, "op": "set_think_ms", "duration_ms": 1},
    ],
)
async def test_invalid_target_fails_before_tts(edit):
    provider = FakeProvider([])
    with pytest.raises(TimelineError):
        await apply_overrides(game(), seats(), provider, edits(edit))
    assert provider.calls == []


@pytest.mark.parametrize("rate", [0, -0.5, 2, float("nan"), float("inf")])
def test_invalid_slowmo_rate(rate):
    with pytest.raises(ValidationError):
        edits({"event_seq": 3, "op": "slowmo", "rate": rate})


async def test_stale_revision_rejected():
    provider = FakeProvider([])
    with pytest.raises(TimelineError, match="base_rev"):
        await apply_overrides(game(), seats(), provider, edits(base_rev=2))
    assert provider.calls == []
