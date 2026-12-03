"""T25 独立可 fold 事件、可复算时钟和确定性注入媒体。"""

from dataclasses import dataclass
from pathlib import Path

from pydantic import TypeAdapter

from pkddz.engine import Event, Seat, fold
from pkddz.show.compile._models import SeatPresentation
from pkddz.tts import SpeechAudio

ADAPTER = TypeAdapter(Event)


def append(events, kind, payload, clock=0):
    events.append(
        ADAPTER.validate_python(
            {
                "game_id": "timeline",
                "seq": len(events),
                "type": kind,
                "ts": "2026-11-28T00:00:00Z",
                "game_clock_ms": clock,
                "payload": payload,
            }
        )
    )


def initial():
    events = []
    append(
        events,
        "GameCreated",
        {
            "deal_id": "deal",
            "dealset_id": "set",
            "perm_idx": 0,
            "seat_map": {"0": "a", "1": "b", "2": "c"},
            "rules_version": "r1",
            "prompt_version": "v1",
            "rules_config": {
                "kicker_same_rank_as_main": False,
                "plane_wings_allow_bomb_cards": False,
                "allow_four_with_two": True,
                "allow_rocket_as_pair_kicker": False,
            },
        },
    )
    append(
        events,
        "Dealt",
        {
            "hands": [list(range(20)), list(range(20, 37)), list(range(37, 54))],
            "bottom": [17, 18, 19],
            "landlord_seat": 0,
        },
    )
    return events


def start(events, turn_id, clock):
    state = fold(events)
    previous = None
    if state.last_move is not None:
        previous = state.last_move.model_dump(mode="json")
    append(
        events,
        "TurnStarted",
        {
            "turn_id": turn_id,
            "seat": int(state.next_seat),
            "lead": previous is None,
            "prev_move": previous,
            "prev_seat": state.last_seat,
            "deadline_ms": clock + 120000,
            "budget": {"time_left_ms": 120000, "queries_left": 16, "submits_left": 2},
        },
        clock,
    )


def play(events, turn_id, seat, clock, *, bomb=False):
    move = {"kind": "pass", "main_rank": -1, "length": 1, "text": "PASS"}
    ids = []
    if seat == 0:
        move = {"kind": "single", "main_rank": 0, "length": 1, "text": "3"}
        ids = [0]
    if bomb:
        move = {"kind": "bomb", "main_rank": 0, "length": 1, "text": "3333"}
        ids = [0, 1, 2, 3]
    append(
        events,
        "ActionPlayed",
        {
            "turn_id": turn_id,
            "seat": seat,
            "request_id": f"r{turn_id}",
            "move": move,
            "card_ids": ids,
            "taunt": None,
            "emotion": "smug",
            "reason": "演出理由不应成为播报",
        },
        clock,
    )


def game(*, bomb=False):
    events = initial()
    start(events, 1, 0)
    play(events, 1, 0, 1000, bomb=bomb)
    start(events, 2, 1000)
    play(events, 2, 1, 11000)
    start(events, 3, 11000)
    play(events, 3, 2, 71000)
    start(events, 4, 71000)
    append(
        events,
        "GameForfeited",
        {
            "fault_seat": 0,
            "fault_agent": "a",
            "cause": "timeout",
            "winner_side": "farmers",
            "scores": [-2, 1, 1],
        },
        71000,
    )
    return events


def seats():
    return tuple(
        SeatPresentation(
            seat=Seat(index),
            agent_id=agent,
            display_name=agent.upper(),
            character=f"test_{index}",
            voice=f"v{index}",
        )
        for index, agent in enumerate(("a", "b", "c"))
    )


def finished_game():
    events = initial()
    for rank in range(5):
        bomb_round(events, rank)
    append(
        events,
        "GameFinished",
        {
            "winner_side": "landlord",
            "scores": [2, -1, -1],
            "bombs": 5,
            "rockets": 0,
            "spring": True,
            "anti_spring": False,
        },
        13,
    )
    return events


def bomb_round(events, rank):
    turn = rank * 3 + 1
    start(events, turn, turn)
    append(
        events,
        "ActionPlayed",
        {
            "turn_id": turn,
            "seat": 0,
            "request_id": f"r{turn}",
            "move": {
                "kind": "bomb",
                "main_rank": rank,
                "length": 1,
                "text": "34567"[rank] * 4,
            },
            "card_ids": list(range(rank * 4, rank * 4 + 4)),
            "taunt": None,
            "emotion": None,
            "reason": None,
        },
        turn,
    )
    if rank < 4:
        start(events, turn + 1, turn + 1)
        play(events, turn + 1, 1, turn + 1)
        start(events, turn + 2, turn + 2)
        play(events, turn + 2, 2, turn + 2)


@dataclass
class FakeProvider:
    """台词替换具有另一真实时长；无 sleep/随机/真实服务。"""

    calls: list

    async def synthesize(self, text, voice_id):
        """返回固定哈希媒体及三种时长，记录精确输入。"""
        self.calls.append((text, voice_id))
        duration = {"v0": 41, "v1": 1000, "v2": 2200}[voice_id]
        if text == "新台词":
            duration = 3301
        envelope = (0.0,) * ((duration + 19) // 20)
        return SpeechAudio(Path(f"/cache/{voice_id[-1]}a.wav"), duration, envelope)


def find(timeline, seq, track):
    return next(
        item for item in timeline.clips if item.event_seq == seq and item.track == track
    )
