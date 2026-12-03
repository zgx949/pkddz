import json

from test_timeline_export import assert_base_export, assert_edited_export, provider
from test_timeline_overlay import assert_contiguous, seek
from timeline_fixtures import game, seats

from pkddz import show
from pkddz.show import (
    Clip,
    Marker,
    Overrides,
    SeatPresentation,
    Timeline,
    TimelineError,
    apply_overrides,
    compile_timeline,
    render_timeline_json,
)
from pkddz.show.compile._models import (
    Clip as LeafClip,
)
from pkddz.show.compile._models import (
    Marker as LeafMarker,
)
from pkddz.show.compile._models import (
    SeatPresentation as LeafSeatPresentation,
)
from pkddz.show.compile._models import (
    Timeline as LeafTimeline,
)
from pkddz.show.compile._models import (
    TimelineError as LeafTimelineError,
)
from pkddz.show.compile._plan import Overrides as LeafOverrides
from pkddz.show.overrides import apply_overrides as leaf_apply_overrides
from pkddz.show.timeline import compile_timeline as leaf_compile_timeline


def test_eight_public_objects_are_the_approved_leaf_objects():
    expected = {
        "Clip": LeafClip,
        "Marker": LeafMarker,
        "SeatPresentation": LeafSeatPresentation,
        "Timeline": LeafTimeline,
        "TimelineError": LeafTimelineError,
        "Overrides": LeafOverrides,
        "apply_overrides": leaf_apply_overrides,
        "compile_timeline": leaf_compile_timeline,
    }
    assert set(expected) <= set(show.__all__)
    assert tuple(
        map(
            id,
            (
                Clip,
                Marker,
                SeatPresentation,
                Timeline,
                TimelineError,
                Overrides,
                apply_overrides,
                compile_timeline,
            ),
        )
    ) == tuple(map(id, expected.values()))
    assert all(getattr(show, name) is value for name, value in expected.items())


async def test_public_t26_to_compile_six_edits_and_t27(tmp_path):
    media = provider(tmp_path)
    events = game()
    base = await compile_timeline(events, seats(), media)
    assert_base_export(base, media.sources)
    changes = Overrides.model_validate(
        {
            "base_rev": 1,
            "edits": [
                {"event_seq": 2, "op": "set_think_ms", "duration_ms": 2500},
                {"event_seq": 3, "op": "set_camera", "preset": "top"},
                {"event_seq": 3, "op": "set_taunt", "text": "新台词"},
                {"event_seq": 3, "op": "slowmo", "rate": 0.5},
                {
                    "event_seq": 3,
                    "op": "insert_pause",
                    "after": True,
                    "duration_ms": 4000,
                },
                {"event_seq": 3, "op": "add_marker", "label": "公开入口"},
            ],
        }
    )
    result = await apply_overrides(events, seats(), media, changes)
    assert isinstance(result, Timeline)
    assert_edited_export(result, media.sources)
    assert result.markers == (Marker(t_ms=2500, label="公开入口"),)
    assert_contiguous(result)
    assert seek(result, 21999)["scores"] == [-2, 1, 1]
    decoded = json.loads(render_timeline_json(result.model_dump(mode="json")))
    assert Timeline.model_validate(decoded) == result
