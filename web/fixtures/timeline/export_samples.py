"""T29 测试准备：只读真实 T25 编译与 engine.fold，绝不在求值运行时执行。"""

import asyncio
import hashlib
import json
from itertools import chain
from pathlib import Path

from pydantic import JsonValue
from test_timeline_overlay import rocket_forfeit_events
from timeline_fixtures import (
    FakeProvider,
    append,
    finished_game,
    game,
    initial,
    seats,
)

from pkddz.core import RANK_SYMBOLS, CardId, card_id_to_rank
from pkddz.engine import Event, GameState, fold
from pkddz.show import Overrides, Timeline, apply_overrides, compile_timeline

OUTPUT = Path(__file__).parents[2] / "tests/timeline/fixtures/backend-samples.json"


def hand_text(cards: tuple[int, ...]) -> str:
    """用公开 core 点数转换核验手牌；不调用 show 的快照函数。"""
    ranks = tuple(card_id_to_rank(CardId(card)) for card in cards)
    symbols = tuple(RANK_SYMBOLS[rank] for rank in sorted(ranks))
    return "".join(symbols)


def folded_overlay(state: GameState) -> dict[str, JsonValue]:
    """从真实 fold 独立投影八字段期望值，禁止读取编译 overlay payload。"""
    hands: dict[str, JsonValue] = {"0": "", "1": "", "2": ""}
    counts: dict[str, JsonValue] = {"0": 0, "1": 0, "2": 0}
    if state.hands is not None:
        hands = {str(seat): hand_text(hand) for seat, hand in enumerate(state.hands)}
        counts = {str(seat): len(hand) for seat, hand in enumerate(state.hands)}
    turn_id = None
    seat = None
    if state.turn_open and state.turn is not None:
        turn_id = state.turn.payload.turn_id
        seat = int(state.turn.payload.seat)
    scores: list[JsonValue] = [0, 0, 0]
    if state.result is not None:
        scores = list(state.result.payload.scores)
    last_move: JsonValue = None
    if state.last_move is not None and state.last_seat is not None:
        last_move = {
            "seat": int(state.last_seat),
            "move": state.last_move.model_dump(mode="json"),
        }
    return {
        "hands": hands,
        "cards_left": counts,
        "landlord_seat": 0,
        "last_move": last_move,
        "status": state.status.value,
        "turn_id": turn_id,
        "seat": seat,
        "scores": scores,
    }


def sample(events: list[Event], timeline: Timeline) -> dict[str, JsonValue]:
    """同时存真实事件、逐前缀 fold 及公开编译 wire，记录未改事件的哈希。"""
    event_json = [event.model_dump(mode="json") for event in events]
    event_bytes = "\n".join(event.model_dump_json() for event in events).encode()
    folds: dict[str, JsonValue] = {
        str(index): folded_overlay(fold(events[: index + 1]))
        for index in range(len(events))
    }
    return {
        "timeline": timeline.model_dump(mode="json"),
        "events": event_json,
        "folds": folds,
        "event_sha256": hashlib.sha256(event_bytes).hexdigest(),
    }


def resumed_events() -> list[Event]:
    """原回合暂停再恢复，后续事件只重排 seq，比赛时钟不倒退。"""
    original = game()
    events = original[:3]
    append(
        events,
        "TurnSuspended",
        {"turn_id": 1, "cause": "provider_error", "detail": "offline"},
        500,
    )
    append(events, "TurnResumed", {"turn_id": 1}, 500)
    events.extend(
        event.model_copy(update={"seq": event.seq + 2}) for event in original[3:]
    )
    return events


def edit_cases() -> dict[str, list[dict[str, JsonValue]]]:
    """六种覆盖各自以及合并真实输出；视觉慢放不改音频真实长度。"""
    edits: dict[str, list[dict[str, JsonValue]]] = {
        "set_camera": [{"op": "set_camera", "event_seq": 3, "preset": "top"}],
        "set_taunt": [{"op": "set_taunt", "event_seq": 3, "text": "新台词"}],
        "set_think_ms": [{"op": "set_think_ms", "event_seq": 2, "duration_ms": 1}],
        "insert_pause": [
            {"op": "insert_pause", "event_seq": 3, "after": True, "duration_ms": 17}
        ],
        "slowmo": [{"op": "slowmo", "event_seq": 3, "rate": 0.3}],
        "add_marker": [{"op": "add_marker", "event_seq": 3, "label": "highlight"}],
    }
    edits["combined"] = list(chain.from_iterable(edits.values()))
    return edits


async def compile_cases() -> dict[str, JsonValue]:
    """仅调用已合公开 compile_timeline/apply_overrides，不访问媒体 URL。"""
    suspended = game()[:5]
    append(
        suspended,
        "TurnSuspended",
        {"turn_id": 2, "cause": "provider_error", "detail": ""},
        1000,
    )
    cases = {
        "base": game(),
        "bomb": game(bomb=True),
        "finished": finished_game(),
        "rocket_forfeit": rocket_forfeit_events(),
        "suspended": suspended,
        "resumed": resumed_events(),
        "zero_created": initial()[:1],
        "zero_dealt": initial(),
    }
    result: dict[str, JsonValue] = {}
    for name, events in cases.items():
        timeline = await compile_timeline(events, seats(), FakeProvider([]))
        result[name] = sample(events, timeline)
    for name, edits in edit_cases().items():
        changes = Overrides.model_validate({"base_rev": 1, "edits": edits})
        timeline = await apply_overrides(game(), seats(), FakeProvider([]), changes)
        result[name] = sample(game(), timeline)
    result["visible_resume"] = await visible_resume()
    return result


async def visible_resume() -> dict[str, JsonValue]:
    """给零演出时长的暂停/恢复事实留可观察区间。"""
    events = resumed_events()
    edits = [
        {"op": "insert_pause", "event_seq": 0, "after": False, "duration_ms": 7},
        {"op": "insert_pause", "event_seq": 1, "after": True, "duration_ms": 11},
        {"op": "insert_pause", "event_seq": 3, "after": True, "duration_ms": 300},
        {"op": "insert_pause", "event_seq": 4, "after": True, "duration_ms": 200},
    ]
    changes = Overrides.model_validate({"base_rev": 1, "edits": edits})
    timeline = await apply_overrides(events, seats(), FakeProvider([]), changes)
    return sample(events, timeline)


if __name__ == "__main__":
    OUTPUT.write_text(
        json.dumps(asyncio.run(compile_cases()), ensure_ascii=False, sort_keys=True)
        + "\n"
    )
