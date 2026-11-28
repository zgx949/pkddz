"""T-07 专属的合成事件样本，不依赖动作生成、计分或存储模块。"""

from dataclasses import asdict
from itertools import chain

from pydantic import TypeAdapter

from pkddz.core import RulesConfig, classify, parse
from pkddz.engine.events import Event

EVENT_ADAPTER = TypeAdapter(Event)
RULES = asdict(RulesConfig())
HANDS = (tuple(range(20)), tuple(range(20, 37)), tuple(range(37, 54)))


def event(kind, payload, *, seq=0, game_id="game"):
    """以冻结 wire 字段构造类型化事件。"""
    return EVENT_ADAPTER.validate_python(
        {
            "game_id": game_id,
            "seq": seq,
            "type": kind,
            "ts": "2026-11-28T00:00:00Z",
            "game_clock_ms": seq * 10,
            "payload": payload,
        }
    )


def changed(original, **updates):
    raw = original.model_dump()
    raw.update(updates)
    return EVENT_ADAPTER.validate_python(raw)


def assert_conservation(state):
    assert state.hands is not None
    cards = (*chain.from_iterable(state.hands), *state.played)
    assert len(cards) == 54
    assert len(set(cards)) == 54
    assert set(cards) == set(range(54))


def invalid_streams(events):
    return {
        "empty": [],
        "missing-create": events[1:],
        "first-seq": [changed(events[0], seq=1)],
        "duplicate-create": [events[0], changed(events[0], seq=1)],
        "gap": [events[0], changed(events[1], seq=2)],
        "duplicate-seq": [events[0], changed(events[1], seq=0)],
        "reverse": list(reversed(events)),
        "cross-game": [events[0], changed(events[1], game_id="other")],
    }


def invalid_deals():
    bad = list(HANDS[0])
    bad[0] = 1
    return {
        "duplicate-card": {"hands": (tuple(bad), *HANDS[1:])},
        "missing-card": {"hands": (HANDS[0][1:], *HANDS[1:])},
        "wrong-sizes": {"hands": (HANDS[0][:-1], (19, *HANDS[1]), HANDS[2])},
        "foreign-bottom": {"bottom": (20, 21, 22)},
        "duplicate-bottom": {"bottom": (0, 0, 1)},
    }


def wire(text):
    """使用 T-02 的冻结语义构造一个 wire Move。"""
    move = classify(parse(text), RulesConfig())
    assert move is not None
    return {
        "kind": move.kind.value,
        "main_rank": move.main_rank,
        "length": move.length,
        "text": move.text,
    }


def created_payload():
    return {
        "deal_id": "deal",
        "dealset_id": "dealset",
        "perm_idx": 0,
        "seat_map": {"0": "agent0", "1": "agent1", "2": "agent2"},
        "rules_version": "r1",
        "rules_config": dict(RULES),
        "prompt_version": "v1",
    }


def dealt_payload(hands=HANDS):
    return {"hands": hands, "bottom": hands[0][-3:], "landlord_seat": 0}


def start_payload(turn_id=1, seat=0, previous=None, previous_seat=None):
    return {
        "turn_id": turn_id,
        "seat": seat,
        "lead": previous is None,
        "prev_move": previous,
        "prev_seat": previous_seat,
        "deadline_ms": 120000,
        "budget": {
            "time_left_ms": 120000,
            "queries_left": 16,
            "submits_left": 2,
        },
    }


def played_payload(turn_id=1, seat=0, text="3", card_ids=(0,)):
    return {
        "turn_id": turn_id,
        "seat": seat,
        "request_id": f"request-{turn_id}",
        "move": wire(text),
        "card_ids": card_ids,
        "taunt": None,
        "emotion": None,
        "reason": None,
    }


def rejected_payload():
    return {
        "turn_id": 1,
        "seat": 0,
        "request_id": "request-rejected",
        "raw": "PASS",
        "reason_code": "MUST_PLAY",
        "message": "首出不能 PASS",
        "attempts_left": 1,
    }


def finished_payload(winner="landlord"):
    return {
        "winner_side": winner,
        "scores": (2, -1, -1),
        "bombs": 5,
        "rockets": 0,
        "spring": True,
        "anti_spring": False,
    }


def forfeited_payload(seat=0):
    winner = "landlord"
    scores = (2, -1, -1)
    if seat == 0:
        winner = "farmers"
        scores = (-2, 1, 1)
    return {
        "fault_seat": seat,
        "fault_agent": f"agent{seat}",
        "cause": "timeout",
        "winner_side": winner,
        "scores": scores,
    }


def initial_events(hands=HANDS):
    return [
        event("GameCreated", created_payload()),
        event("Dealt", dealt_payload(hands), seq=1),
        event("TurnStarted", start_payload(), seq=2),
    ]


def append(events, kind, payload):
    events.append(event(kind, payload, seq=len(events)))


def append_bomb_round(events, rank):
    turn_id = rank * 3 + 1
    bomb = "34567"[rank] * 4
    if rank:
        append(events, "TurnStarted", start_payload(turn_id))
    append(
        events,
        "ActionPlayed",
        played_payload(turn_id, 0, bomb, tuple(range(rank * 4, rank * 4 + 4))),
    )
    if rank < 4:
        append_pass(events, turn_id + 1, 1, bomb)
        append_pass(events, turn_id + 2, 2, bomb)


def append_pass(events, turn_id, seat, previous, previous_seat=0):
    append(
        events,
        "TurnStarted",
        start_payload(turn_id, seat, wire(previous), previous_seat),
    )
    append(events, "ActionPlayed", played_payload(turn_id, seat, "PASS", ()))


def landlord_win_events():
    events = initial_events()
    for rank in range(5):
        append_bomb_round(events, rank)
    append(events, "GameFinished", finished_payload())
    return events


def append_farmer_bomb(events, rank):
    turn_id = rank * 3 + 5
    bomb = "89TJ"[rank] * 4
    append(events, "TurnStarted", start_payload(turn_id, 1))
    append(
        events,
        "ActionPlayed",
        played_payload(turn_id, 1, bomb, tuple(range(20 + rank * 4, 24 + rank * 4))),
    )
    if rank < 3:
        append_pass(events, turn_id + 1, 2, bomb, 1)
        append_pass(events, turn_id + 2, 0, bomb, 1)


def farmer_win_events():
    events = initial_events()
    append(events, "ActionPlayed", played_payload())
    append(events, "TurnStarted", start_payload(2, 1, wire("3"), 0))
    append(events, "ActionPlayed", played_payload(2, 1, "Q", (36,)))
    append_pass(events, 3, 2, "Q", 1)
    append_pass(events, 4, 0, "Q", 1)
    for rank in range(4):
        append_farmer_bomb(events, rank)
    payload = finished_payload("farmers")
    payload.update(scores=(-2, 1, 1), bombs=4, spring=False)
    append(events, "GameFinished", payload)
    return events
