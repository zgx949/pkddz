import pytest
from pydantic import ValidationError
from timeline_fixtures import FakeProvider, game, seats

from pkddz.show.compile._models import Clip, Marker, SeatPresentation, Timeline
from pkddz.show.timeline import compile_timeline


@pytest.mark.parametrize(
    "track,payload",
    [
        ("fx", {"fx": "bomb", "seat": 0}),
        ("fx", {"fx": "flying_card"}),
        ("pause", {"duration_ms": 1}),
        ("camera", {"preset": "wide", "transition_ms": -1}),
        ("anim:0", {"anim": "happy"}),
        (
            "audio:0",
            {"src": "/media/audio/aa.wav", "envelope": "aa.env.json", "rate": 0.5},
        ),
        ("subtitle", {"seat": True, "text": "hi"}),
        ("sfx", {"nested": [float("nan")]}),
    ],
)
def test_q020_payloads_reject_extra_fields_unknown_enums_and_nonfinite(track, payload):
    with pytest.raises(ValidationError):
        Clip(
            id="e0:test",
            event_seq=0,
            track=track,
            start_ms=0,
            duration_ms=1,
            payload=payload,
        )


@pytest.mark.parametrize("seat", [True, 1.0, "0", 3])
def test_role_configuration_rejects_noninteger_or_foreign_seat(seat):
    raw = seats()[0].model_dump(mode="json")
    raw["seat"] = seat
    with pytest.raises(ValidationError):
        SeatPresentation.model_validate(raw)


def test_marker_only_supports_frozen_highlight_kind():
    with pytest.raises(ValidationError):
        Marker(t_ms=0, label="x", kind="chapter")


@pytest.mark.parametrize(
    "field,value",
    [
        ("game_id", ""),
        ("rev", 0),
        ("duration_ms", True),
        ("clips", []),
        ("markers", None),
    ],
)
async def test_standard_timeline_rejects_invalid_outer_contract(field, value):
    compiled = await compile_timeline(game(), seats(), FakeProvider([]))
    wire = compiled.model_dump(mode="json")
    wire[field] = value
    with pytest.raises(ValidationError):
        Timeline.model_validate(wire)


async def test_overlay_rejects_flattened_last_move_and_unknown_fields():
    compiled = await compile_timeline(game(), seats(), FakeProvider([]))
    wire = next(
        item.model_dump(mode="json")
        for item in compiled.clips
        if item.event_seq == 3 and item.track == "overlay"
    )
    wire["payload"]["last_move"] = {"seat": 0, "kind": "single", "text": "3"}
    with pytest.raises(ValidationError):
        Clip.model_validate(wire)
    wire["payload"]["last_move"] = None
    wire["payload"]["history"] = []
    with pytest.raises(ValidationError):
        Clip.model_validate(wire)
