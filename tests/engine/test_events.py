"""冻结事件字段、JSON 往返和深层不可变性。"""

import json

import pytest
from event_fixtures import (
    EVENT_ADAPTER,
    created_payload,
    dealt_payload,
    event,
    finished_payload,
    forfeited_payload,
    played_payload,
    rejected_payload,
    start_payload,
    wire,
)
from pydantic import ValidationError

from pkddz.engine.events import WireMove

PAYLOADS = [
    ("GameCreated", created_payload()),
    ("Dealt", dealt_payload()),
    ("TurnStarted", start_payload()),
    (
        "ToolCalled",
        {
            "turn_id": 1,
            "seat": 0,
            "tool": "get_observation",
            "args": {"nested": [None, {"flag": True, "number": 2.5}]},
            "ok": False,
            "ms": 10,
        },
    ),
    ("ActionRejected", rejected_payload()),
    ("ActionPlayed", played_payload()),
    (
        "TurnSuspended",
        {"turn_id": 1, "cause": "provider_error", "detail": "synthetic error"},
    ),
    ("TurnResumed", {"turn_id": 1}),
    ("GameFinished", finished_payload()),
    ("GameForfeited", forfeited_payload()),
]


@pytest.mark.parametrize(("kind", "payload"), PAYLOADS, ids=[p[0] for p in PAYLOADS])
def test_all_frozen_event_fields_roundtrip(kind, payload):
    original = event(kind, payload)
    serialized = original.model_dump_json()
    document = json.loads(serialized)
    assert set(document) == {"game_id", "seq", "type", "ts", "game_clock_ms", "payload"}
    assert set(document["payload"]) == set(payload)
    assert document["type"] == type(original).__name__ == kind
    restored = EVENT_ADAPTER.validate_json(serialized)
    assert restored == original
    assert restored.model_dump_json() == serialized


@pytest.mark.parametrize(("kind", "payload"), PAYLOADS, ids=[p[0] for p in PAYLOADS])
def test_payload_rejects_unknown_field(kind, payload):
    with pytest.raises(ValidationError, match="extra_forbidden"):
        event(kind, {**payload, "unfrozen_field": "unexpected"})


@pytest.mark.parametrize(("kind", "payload"), PAYLOADS, ids=[p[0] for p in PAYLOADS])
def test_payload_requires_fields(kind, payload):
    reduced = dict(payload)
    reduced.pop(next(iter(reduced)))
    with pytest.raises(ValidationError, match="missing"):
        event(kind, reduced)


@pytest.mark.parametrize(
    "timestamp",
    ["not-a-date", "2026-11-28", "2026-11-28T00:00:00", "2026-11-28T08:00:00+08:00"],
)
def test_timestamp_requires_utc(timestamp):
    raw = event("GameCreated", created_payload()).model_dump()
    raw["ts"] = timestamp
    with pytest.raises(ValidationError):
        EVENT_ADAPTER.validate_python(raw)


@pytest.mark.parametrize(
    "timestamp", ["2026-11-28T00:00:00Z", "2026-11-28T00:00:00+00:00"]
)
def test_timestamp_preserves_utc_text(timestamp):
    raw = event("GameCreated", created_payload()).model_dump()
    raw["ts"] = timestamp
    assert EVENT_ADAPTER.validate_python(raw).ts == timestamp


@pytest.mark.parametrize(
    ("key", "value"),
    [("seq", -1), ("seq", True), ("seq", "0"), ("game_clock_ms", -1)],
)
def test_envelope_integer_validation(key, value):
    raw = event("GameCreated", created_payload()).model_dump()
    raw[key] = value
    with pytest.raises(ValidationError):
        EVENT_ADAPTER.validate_python(raw)


def test_wire_move_has_exactly_four_fields():
    move = WireMove.model_validate(wire("34567"))
    assert move.model_dump(mode="json") == {
        "kind": "straight",
        "main_rank": 4,
        "length": 5,
        "text": "34567",
    }
    with pytest.raises(ValidationError, match="extra_forbidden"):
        WireMove.model_validate({**wire("3"), "cards": [1]})


def test_created_copies_and_freezes_seat_map_and_rules():
    raw = created_payload()
    created = event("GameCreated", raw)
    raw["seat_map"]["0"] = "changed"
    raw["rules_config"]["allow_four_with_two"] = False
    assert created.payload.seat_map["0"] == "agent0"
    assert created.payload.rules_config.allow_four_with_two is True
    with pytest.raises(TypeError):
        created.payload.seat_map["0"] = "changed"
    with pytest.raises(ValidationError, match="frozen_instance"):
        created.payload.rules_config.allow_four_with_two = False


def test_tool_args_are_deeply_immutable_and_detached():
    raw = PAYLOADS[3][1].copy()
    raw["args"] = {"nested": [{"cards": [1, 2]}]}
    called = event("ToolCalled", raw)
    before = called.model_dump_json()
    raw["args"]["nested"][0]["cards"].append(3)
    with pytest.raises(TypeError):
        called.payload.args["nested"][0]["cards"] = ()
    assert called.payload.args["nested"][0]["cards"] == (1, 2)
    assert called.model_dump_json() == before


def test_event_payload_and_arrays_are_immutable():
    raw = dealt_payload()
    raw["hands"] = [list(hand) for hand in raw["hands"]]
    dealt = event("Dealt", raw)
    raw["hands"][0].clear()
    assert len(dealt.payload.hands[0]) == 20
    with pytest.raises(ValidationError, match="frozen_instance"):
        dealt.seq = 100
    with pytest.raises(ValidationError, match="frozen_instance"):
        dealt.payload.landlord_seat = 1
    with pytest.raises(TypeError):
        dealt.payload.hands[0][0] = 1


@pytest.mark.parametrize(
    "seat_map", [{"0": "a"}, {"0": "a", "1": "b", "2": "c", "3": "d"}]
)
def test_created_requires_exact_seat_keys(seat_map):
    with pytest.raises(ValidationError):
        event("GameCreated", {**created_payload(), "seat_map": seat_map})


@pytest.mark.parametrize("seat", [-1, 3, True, "0"])
def test_turn_requires_integer_seat(seat):
    with pytest.raises(ValidationError):
        event("TurnStarted", {**start_payload(), "seat": seat})


@pytest.mark.parametrize("card_ids", [(-1,), (54,), (True,), ("1",)])
def test_card_ids_require_physical_integers(card_ids):
    with pytest.raises(ValidationError):
        event("ActionPlayed", {**played_payload(), "card_ids": card_ids})


@pytest.mark.parametrize("landlord", [1, 2, True])
def test_dealt_landlord_is_frozen_to_zero(landlord):
    with pytest.raises(ValidationError):
        event("Dealt", {**dealt_payload(), "landlord_seat": landlord})


@pytest.mark.parametrize("bottom", [(0, 1), (0, 1, 2, 3)])
def test_bottom_has_exactly_three_cards(bottom):
    with pytest.raises(ValidationError):
        event("Dealt", {**dealt_payload(), "bottom": bottom})


def test_enum_and_budget_boundaries():
    payload = start_payload()
    payload["budget"]["queries_left"] = -1
    with pytest.raises(ValidationError):
        event("TurnStarted", payload)
    with pytest.raises(ValidationError):
        event("TurnSuspended", {"turn_id": 1, "cause": "timeout", "detail": ""})
    with pytest.raises(ValidationError):
        event("GameFinished", {**finished_payload(), "winner_side": "seat0"})


@pytest.mark.parametrize("args", [{1, 2}, b"bytes", {"bad": float("nan")}])
def test_tool_args_require_json_values(args):
    with pytest.raises(ValidationError):
        event("ToolCalled", {**PAYLOADS[3][1], "args": args})
