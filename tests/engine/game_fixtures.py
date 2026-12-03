"""T-10 专属真实 SQLite/事件样例及可信预算快照；没有替换前置实现。"""

from dataclasses import replace

from event_fixtures import initial_events

from pkddz.engine.events import Budget
from pkddz.engine.play.game_context import ExecutionContext
from pkddz.store import GameRecord, append_events, create_game, open_database


def context(state):
    return ExecutionContext(
        ts="2026-11-28T00:00:00Z",
        game_clock_ms=len(state.events) * 10,
        deadline_ms=len(state.events) * 10 + 120000,
        budget=Budget(time_left_ms=120000, queries_left=16, submits_left=2),
    )


def fault_context(state, cause):
    return replace(context(state), fault=cause)


def database(path, events=None):
    if events is None:
        events = initial_events()
    connection = open_database(path)
    create_game(
        connection,
        GameRecord(
            id="game",
            track_id="track",
            deal_id="deal",
            perm_idx=0,
            seat_map={"0": "agent0", "1": "agent1", "2": "agent2"},
        ),
    )
    append_events(connection, "game", [item.model_dump(mode="json") for item in events])
    return connection
