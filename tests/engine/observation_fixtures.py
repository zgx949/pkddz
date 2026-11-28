"""T-09 专属真实事件样本；私有标记只写入既有事件允许的字段。"""

from event_fixtures import (
    HANDS,
    append,
    changed,
    created_payload,
    event,
    initial_events,
    played_payload,
    rejected_payload,
    start_payload,
)

from pkddz.engine import Budget, fold

PRIVATE_MARKERS = (
    "PRIVATE-DEAL-SECRET",
    "PRIVATE-DEALSET-SEED",
    "PRIVATE-PROMPT-CONFIG",
    "PRIVATE-TOOL-SEED",
    "PRIVATE-FUTURE-DECK",
    "PRIVATE-REJECTED-RAW",
    "PRIVATE-REJECTED-MESSAGE",
    "PRIVATE-TAUNT",
    "PRIVATE-REASON",
    "PRIVATE-REQUEST",
    "PRIVATE-AGENT-0",
    "PRIVATE-AGENT-1",
    "PRIVATE-AGENT-2",
    "PRIVATE-SUSPEND-DETAIL",
)
REMAINING = Budget(time_left_ms=95000, queries_left=7, submits_left=1)
INITIAL_HAND_TEXTS = (
    "33334444555566667777",
    "88889999TTTTJJJJQ",
    "QQQKKKKAAAA2222XD",
)
CURRENT_HAND_TEXTS = (
    "3334444555566667777",
    "8889999TTTTJJJJQ",
    "QQKKKKAAAA2222X",
)


def private_initial_events():
    events = initial_events()
    payload = {
        **created_payload(),
        "deal_id": PRIVATE_MARKERS[0],
        "dealset_id": PRIVATE_MARKERS[1],
        "prompt_version": PRIVATE_MARKERS[2],
        "seat_map": {
            "0": "PRIVATE-AGENT-0",
            "1": "PRIVATE-AGENT-1",
            "2": "PRIVATE-AGENT-2",
        },
    }
    events[0] = event("GameCreated", payload)
    return events


def _append_private_records(events):
    append(
        events,
        "ToolCalled",
        {
            "turn_id": 1,
            "seat": 0,
            "tool": "submit_action",
            "args": {
                "cards": "XD",
                "nested": [
                    {"seed": "PRIVATE-TOOL-SEED", "hands": list(map(list, HANDS))}
                ],
                "future": ["PRIVATE-FUTURE-DECK", list(range(53, -1, -1))],
            },
            "ok": False,
            "ms": 100,
        },
    )
    payload = {
        **rejected_payload(),
        "raw": "PRIVATE-REJECTED-RAW",
        "message": "PRIVATE-REJECTED-MESSAGE",
    }
    append(events, "ActionRejected", payload)


def _start(events, turn_id, seat):
    state = fold(events)
    append(
        events,
        "TurnStarted",
        start_payload(turn_id, seat, state.last_move, state.last_seat),
    )


def _append_action(events, spec):
    turn_id, seat, text, card_ids = spec
    if turn_id != 1:
        _start(events, turn_id, seat)
    payload = {
        **played_payload(turn_id, seat, text, card_ids),
        "request_id": f"PRIVATE-REQUEST-{turn_id}",
        "taunt": "PRIVATE-TAUNT",
        "emotion": "shocked",
        "reason": "PRIVATE-REASON",
    }
    append(events, "ActionPlayed", payload)


def scenario_events():
    """公开三家动作、两轮 PASS 重置，最终座位 2 在第 9 回合首出。"""
    events = private_initial_events()
    _append_private_records(events)
    actions = (
        (1, 0, "3", (0,)),
        (2, 1, "8", (20,)),
        (3, 2, "Q", (37,)),
        (4, 0, "PASS", ()),
        (5, 1, "PASS", ()),
        (6, 2, "D", (53,)),
        (7, 0, "PASS", ()),
        (8, 1, "PASS", ()),
    )
    for spec in actions:
        _append_action(events, spec)
    _start(events, 9, 2)
    return events


def through(kind, turn_id):
    events = scenario_events()
    index = next(
        index
        for index, item in enumerate(events)
        if item.type == kind and item.payload.turn_id == turn_id
    )
    return events[: index + 1]


def suspended_events():
    events = scenario_events()
    append(
        events,
        "TurnSuspended",
        {"turn_id": 9, "cause": "provider_error", "detail": PRIVATE_MARKERS[-1]},
    )
    return events


def forfeited_events():
    events = scenario_events()
    append(
        events,
        "GameForfeited",
        {
            "fault_seat": 2,
            "fault_agent": "PRIVATE-AGENT-2",
            "cause": "timeout",
            "winner_side": "landlord",
            "scores": (2, -1, -1),
        },
    )
    return events


def replace_private_metadata(events, secret):
    """改变私有建局信息和演出内容，保持真实公开动作与手牌不变。"""
    result = []
    for item in events:
        payload = item.payload.model_dump(mode="json")
        if item.type == "GameCreated":
            payload.update(deal_id=secret, dealset_id=secret, prompt_version=secret)
            payload["seat_map"] = dict.fromkeys(("0", "1", "2"), secret)
        if item.type == "ActionPlayed":
            payload.update(
                taunt=secret, reason=secret, emotion="sad", request_id=secret
            )
        result.append(changed(item, payload=payload))
    return result
