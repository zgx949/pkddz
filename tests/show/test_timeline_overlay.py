import pytest
from timeline_fixtures import (
    ADAPTER,
    FakeProvider,
    append,
    find,
    finished_game,
    game,
    initial,
    seats,
    start,
)

from pkddz.show.compile._plan import Overrides
from pkddz.show.overrides import apply_overrides
from pkddz.show.timeline import compile_timeline

FIELDS = {
    "status",
    "landlord_seat",
    "turn_id",
    "seat",
    "hands",
    "cards_left",
    "last_move",
    "scores",
}
SINGLE = {
    "seat": 0,
    "move": {"kind": "single", "main_rank": 0, "length": 1, "text": "3"},
}


def overlays(timeline):
    return [item for item in timeline.clips if item.track == "overlay"]


def seek(timeline, time):
    clips = overlays(timeline)
    if time == timeline.duration_ms:
        return clips[-1].payload
    matches = [
        item.payload
        for item in clips
        if item.start_ms <= time < item.start_ms + item.duration_ms
    ]
    assert len(matches) == 1
    return matches[0]


def assert_contiguous(timeline):
    clips = overlays(timeline)
    assert clips[0].start_ms == 0
    cursor = 0
    previous = -1
    for item in clips:
        assert item.start_ms == cursor
        assert item.start_ms > previous
        assert set(item.payload) == FIELDS
        assert item.payload["landlord_seat"] == 0
        assert (item.payload["turn_id"] is None) == (item.payload["seat"] is None)
        assert_hand_counts(item.payload)
        previous = item.start_ms
        cursor += item.duration_ms
    assert cursor == timeline.duration_ms


def assert_hand_counts(payload):
    hands = payload["hands"]
    assert set(hands) == {"0", "1", "2"}
    assert payload["cards_left"] == {key: len(text) for key, text in hands.items()}
    assert all(text != "PASS" for text in hands.values())


async def test_exact_base_intervals_and_arbitrary_backward_forward_seek():
    timeline = await compile_timeline(game(), seats(), FakeProvider([]))
    expected = [
        (2, 0, 800),
        (3, 800, 1000),
        (4, 1800, 2398),
        (5, 4198, 1200),
        (6, 5398, 3000),
        (7, 8398, 2400),
        (8, 10798, 800),
        (9, 11598, 2000),
    ]
    assert [
        (c.event_seq, c.start_ms, c.duration_ms) for c in overlays(timeline)
    ] == expected
    assert_contiguous(timeline)
    assert seek(timeline, 13598)["status"] == "FORFEITED"
    assert seek(timeline, 13598)["turn_id"] is None
    assert seek(timeline, 13598)["scores"] == [-2, 1, 1]
    assert seek(timeline, 0)["hands"] == {
        "0": "33334444555566667777",
        "1": "88889999TTTTJJJJQ",
        "2": "QQQKKKKAAAA2222XD",
    }
    assert seek(timeline, 1000)["hands"]["0"] == "3334444555566667777"
    probes = [
        (8398, None, None),
        (1800, 2, SINGLE),
        (0, 1, None),
        (4198, None, SINGLE),
        (5398, 3, SINGLE),
        (800, None, SINGLE),
        (799, 1, None),
        (10798, 4, None),
        (11598, None, None),
    ]
    assert [
        (seek(timeline, t)["turn_id"], seek(timeline, t)["last_move"])
        for t, _, _ in probes
    ] == [(turn, move) for _, turn, move in probes]


async def test_created_and_dealt_at_zero_duration_have_one_complete_snapshot():
    created = await compile_timeline(initial()[:1], seats(), FakeProvider([]))
    assert created.duration_ms == 0
    assert len(overlays(created)) == 1
    assert seek(created, 0) == {
        "status": "CREATED",
        "landlord_seat": 0,
        "turn_id": None,
        "seat": None,
        "hands": {"0": "", "1": "", "2": ""},
        "cards_left": {"0": 0, "1": 0, "2": 0},
        "last_move": None,
        "scores": [0, 0, 0],
    }
    dealt = await compile_timeline(initial(), seats(), FakeProvider([]))
    assert dealt.duration_ms == 0
    assert len(overlays(dealt)) == 1
    assert seek(dealt, 0)["status"] == "DEALT"
    assert seek(dealt, 0)["cards_left"] == {"0": 20, "1": 17, "2": 17}


async def test_pauses_preserve_created_dealt_suspended_and_resumed_snapshots():
    events = game()[:6]
    start(events, 3, 11000)
    append(
        events, "TurnSuspended", {"turn_id": 3, "cause": "manual", "detail": ""}, 11500
    )
    append(events, "TurnResumed", {"turn_id": 3}, 11500)
    changes = pause_visibility_edits()
    timeline = await apply_overrides(events, seats(), FakeProvider([]), changes)
    assert timeline.duration_ms == 6716  # 18 + 5398 + 800 + 300 + 200.
    assert seek(timeline, 0)["status"] == "CREATED"
    assert seek(timeline, 7)["status"] == "DEALT"
    assert seek(timeline, 18)["turn_id"] == 1
    assert seek(timeline, 6216)["status"] == "SUSPENDED"
    assert seek(timeline, 6516)["status"] == "PLAYING"
    assert seek(timeline, 6216)["last_move"] == SINGLE
    assert seek(timeline, 6216)["turn_id"] == 3
    assert seek(timeline, 6216)["seat"] == 2
    assert seek(timeline, 6716)["turn_id"] == 3
    assert_contiguous(timeline)


@pytest.mark.parametrize(
    "edit,duration,next_turn",
    [
        ({"op": "set_camera", "event_seq": 3, "preset": "top"}, 13598, 1800),
        ({"op": "set_taunt", "event_seq": 3, "text": "新台词"}, 16099, 4301),
        ({"op": "set_think_ms", "event_seq": 2, "duration_ms": 1}, 12799, 1001),
        (
            {"op": "insert_pause", "event_seq": 3, "after": True, "duration_ms": 17},
            13615,
            1817,
        ),
        ({"op": "slowmo", "event_seq": 3, "rate": 0.3}, 15931, 4133),
        ({"op": "add_marker", "event_seq": 3, "label": "highlight"}, 13598, 1800),
    ],
)
async def test_all_six_edits_rebuild_continuous_snapshots(edit, duration, next_turn):
    changes = Overrides.model_validate({"base_rev": 1, "edits": [edit]})
    timeline = await apply_overrides(game(), seats(), FakeProvider([]), changes)
    assert timeline.duration_ms == duration
    assert seek(timeline, next_turn)["turn_id"] == 2
    assert seek(timeline, next_turn - 1)["turn_id"] is None
    assert seek(timeline, duration)["scores"] == [-2, 1, 1]
    assert seek(timeline, 0)["turn_id"] == 1
    assert_contiguous(timeline)


async def test_finished_keeps_winning_nested_move_and_empty_hand_text():
    timeline = await compile_timeline(finished_game(), seats(), FakeProvider([]))
    payload = seek(timeline, 34300)
    assert payload["status"] == "FINISHED"
    assert payload["hands"]["0"] == ""
    assert payload["last_move"] == {
        "seat": 0,
        "move": {"kind": "bomb", "main_rank": 4, "length": 1, "text": "7777"},
    }
    assert payload["turn_id"] is None
    assert payload["seat"] is None
    assert payload["scores"] == [2, -1, -1]
    assert_contiguous(timeline)


def pause_visibility_edits():
    return Overrides.model_validate(
        {
            "base_rev": 1,
            "edits": [
                {
                    "event_seq": 0,
                    "op": "insert_pause",
                    "after": False,
                    "duration_ms": 7,
                },
                {
                    "event_seq": 1,
                    "op": "insert_pause",
                    "after": True,
                    "duration_ms": 11,
                },
                {
                    "event_seq": 7,
                    "op": "insert_pause",
                    "after": True,
                    "duration_ms": 300,
                },
                {
                    "event_seq": 8,
                    "op": "insert_pause",
                    "after": True,
                    "duration_ms": 200,
                },
            ],
        }
    )


async def test_rocket_forfeit_retains_full_move_without_fault_seat_as_active():
    events = rocket_forfeit_events()
    timeline = await compile_timeline(events, seats(), FakeProvider([]))
    payload = seek(timeline, timeline.duration_ms)
    assert payload["status"] == "FORFEITED"
    assert (payload["turn_id"], payload["seat"]) == (None, None)
    assert payload["scores"] == [2, -1, -1]
    assert payload["last_move"] == {
        "seat": 0,
        "move": {"kind": "rocket", "main_rank": 14, "length": 1, "text": "XD"},
    }
    assert find(timeline, 3, "fx").payload == {"fx": "rocket"}
    assert_contiguous(timeline)


async def test_suspended_prefix_has_unique_final_endpoint_snapshot():
    events = game()[:5]
    append(
        events,
        "TurnSuspended",
        {"turn_id": 2, "cause": "provider_error", "detail": ""},
        1000,
    )
    timeline = await compile_timeline(events, seats(), FakeProvider([]))
    assert timeline.duration_ms == 2600
    payload = seek(timeline, 2600)
    assert payload["status"] == "SUSPENDED"
    assert (payload["turn_id"], payload["seat"]) == (2, 1)
    assert payload["last_move"] == SINGLE
    assert overlays(timeline)[-1].duration_ms == 0
    assert_contiguous(timeline)


async def test_pause_before_created_keeps_single_overlay_id():
    edits = Overrides.model_validate(
        {
            "base_rev": 1,
            "edits": [
                {
                    "event_seq": 0,
                    "op": "insert_pause",
                    "after": False,
                    "duration_ms": 7,
                },
            ],
        }
    )
    timeline = await apply_overrides(initial()[:1], seats(), FakeProvider([]), edits)
    assert timeline.duration_ms == 7
    assert len(overlays(timeline)) == 1
    assert overlays(timeline)[0].duration_ms == 7
    assert seek(timeline, 0)["status"] == seek(timeline, 7)["status"] == "CREATED"


async def test_wire_output_independence_and_complete_six_field_clips():
    timeline = await compile_timeline(game(), seats(), FakeProvider([]))
    wire = timeline.model_dump(mode="json")
    assert all(
        set(item) == {"id", "event_seq", "track", "start_ms", "duration_ms", "payload"}
        for item in wire["clips"]
    )
    first = next(item for item in wire["clips"] if item["track"] == "overlay")
    first["payload"]["hands"]["0"] = "changed"
    assert seek(timeline, 0)["hands"]["0"] == "33334444555566667777"


def rocket_forfeit_events():
    events = game()[:5]
    raw = events[1].model_dump(mode="json")
    raw["payload"]["hands"][0][-2:] = [52, 53]
    raw["payload"]["hands"][2][-2:] = [18, 19]
    raw["payload"]["bottom"] = [17, 52, 53]
    events[1] = ADAPTER.validate_python(raw)
    raw = events[3].model_dump(mode="json")
    raw["payload"]["move"] = {
        "kind": "rocket",
        "main_rank": 14,
        "length": 1,
        "text": "XD",
    }
    raw["payload"]["card_ids"] = [52, 53]
    events[3] = ADAPTER.validate_python(raw)
    raw = events[4].model_dump(mode="json")
    raw["payload"]["prev_move"] = events[3].payload.move.model_dump(mode="json")
    events[4] = ADAPTER.validate_python(raw)
    append(
        events,
        "GameForfeited",
        {
            "fault_seat": 1,
            "fault_agent": "b",
            "cause": "timeout",
            "winner_side": "landlord",
            "scores": [2, -1, -1],
        },
        1000,
    )
    return events
