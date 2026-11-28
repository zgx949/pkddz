"""T-08 专属合成数据；通过公共 engine Event 验证 wire，与 store 实现独立。"""

from dataclasses import asdict

from pydantic import TypeAdapter

from pkddz.core import RulesConfig
from pkddz.engine import Event
from pkddz.store import GameRecord, LlmCall

EVENTS = TypeAdapter(Event)
TIMESTAMP = "2026-11-28T00:00:00Z"
SEATS = {"0": "a", "1": "b", "2": "c"}


def game(game_id="g"):
    return GameRecord(
        id=game_id, track_id="track", deal_id="deal", perm_idx=0, seat_map=dict(SEATS)
    )


def event(kind="GameCreated", *, seq=0, game_id="g", payload=None, ts=TIMESTAMP):
    if payload is None:
        payload = {
            "deal_id": "deal",
            "dealset_id": "dealset",
            "perm_idx": 0,
            "seat_map": dict(SEATS),
            "rules_version": "r1",
            "rules_config": asdict(RulesConfig()),
            "prompt_version": "v1",
        }
    validated = EVENTS.validate_python(
        {
            "game_id": game_id,
            "seq": seq,
            "type": kind,
            "ts": ts,
            "game_clock_ms": seq * 10,
            "payload": payload,
        }
    )
    return validated.model_dump(mode="json")


def initial_events():
    hands = [list(range(20)), list(range(20, 37)), list(range(37, 54))]
    return [
        event(),
        event(
            "Dealt",
            seq=1,
            payload={"hands": hands, "bottom": [17, 18, 19], "landlord_seat": 0},
        ),
        event("TurnStarted", seq=2, payload=turn_payload()),
    ]


def turn_payload(turn_id=1, seat=0, previous=None):
    previous_seat = None
    if previous is not None:
        previous_seat = 0
    return {
        "turn_id": turn_id,
        "seat": seat,
        "lead": previous is None,
        "prev_move": previous,
        "prev_seat": previous_seat,
        "deadline_ms": 120000,
        "budget": {"time_left_ms": 120000, "queries_left": 16, "submits_left": 2},
    }


def tool_event(seq=3, *, args=None, ts=TIMESTAMP):
    return event(
        "ToolCalled",
        seq=seq,
        ts=ts,
        payload={
            "turn_id": 1,
            "seat": 0,
            "tool": "get_observation",
            "args": args,
            "ok": True,
            "ms": 12,
        },
    )


def forfeited_events():
    return [
        *initial_events(),
        tool_event(),
        event(
            "TurnSuspended",
            seq=4,
            payload={"turn_id": 1, "cause": "provider_error", "detail": "synthetic"},
        ),
        event("TurnResumed", seq=5, payload={"turn_id": 1}),
        event(
            "ActionRejected",
            seq=6,
            payload={
                "turn_id": 1,
                "seat": 0,
                "request_id": "rejected",
                "raw": "PASS",
                "reason_code": "MUST_PLAY",
                "message": "首出不能 PASS",
                "attempts_left": 1,
            },
        ),
        event(
            "GameForfeited",
            seq=7,
            payload={
                "fault_seat": 0,
                "fault_agent": "a",
                "cause": "timeout",
                "winner_side": "farmers",
                "scores": [-2, 1, 1],
            },
        ),
    ]


def played(seq, turn_id, text, ids, *, seat=0):
    kind, main_rank = "pass", -1
    if text != "PASS":
        kind, main_rank = "bomb", "34567".index(text[0])
    return event(
        "ActionPlayed",
        seq=seq,
        payload={
            "turn_id": turn_id,
            "seat": seat,
            "request_id": f"r-{turn_id}",
            "move": {"kind": kind, "main_rank": main_rank, "length": 1, "text": text},
            "card_ids": ids,
            "taunt": "合成台词",
            "emotion": "smug",
            "reason": "合成理由",
        },
    )


def bomb_round(events, rank):
    turn_id = rank * 3 + 1
    text = "34567"[rank] * 4
    if rank:
        events.append(
            event("TurnStarted", seq=len(events), payload=turn_payload(turn_id))
        )
    ids = list(range(rank * 4, rank * 4 + 4))
    action = played(len(events), turn_id, text, ids)
    events.append(action)
    if rank < 4:
        append_passes(events, turn_id, action["payload"]["move"])


def append_passes(events, turn_id, previous):
    for seat in (1, 2):
        events.append(
            event(
                "TurnStarted",
                seq=len(events),
                payload=turn_payload(turn_id + seat, seat, previous),
            )
        )
        events.append(played(len(events), turn_id + seat, "PASS", [], seat=seat))


def finished_events():
    events = initial_events()
    for rank in range(5):
        bomb_round(events, rank)
    events.append(
        event(
            "GameFinished",
            seq=len(events),
            payload={
                "winner_side": "landlord",
                "scores": [2, -1, -1],
                "bombs": 5,
                "rockets": 0,
                "spring": True,
                "anti_spring": False,
            },
        )
    )
    return events


def call(call_id="call", *, ts=TIMESTAMP, game_id="g"):
    return LlmCall(
        id=call_id,
        game_id=game_id,
        turn_id=1,
        seat=0,
        agent_id="a",
        request={"messages": [{"content": "synthetic"}], "call_marker": call_id},
        response={"text": "3333"},
        input_tokens=123,
        output_tokens=12,
        cost_usd=0.001,
        latency_ms=321,
        error=None,
        ts=ts,
    )
