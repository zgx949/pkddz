"""T-10 的存储边界：真实 fold 校验后原子追加事件、首次响应和派生缓存。"""

import sqlite3
from collections.abc import Sequence

from pydantic import TypeAdapter

from pkddz.engine.events import Event
from pkddz.engine.state import GameState, apply, fold
from pkddz.store import (
    ActionRequest,
    GameCache,
    append_events,
    read_events,
    transaction,
    update_game_cache,
)

_EVENT = TypeAdapter(Event)


def load_state(connection: sqlite3.Connection, game_id: str) -> GameState:
    """从持久化事实恢复，不使用 games 缓存代替真实 fold；坏事件抛验证异常。"""
    events = [_EVENT.validate_python(raw) for raw in read_events(connection, game_id)]
    return fold(events)


def persist(
    connection: sqlite3.Connection,
    state: GameState,
    events: Sequence[Event],
    *,
    request: ActionRequest | None = None,
) -> GameState:
    """同一事务保存有效事件、幂等结果与缓存，成功后才返回新内存状态。

    调用方在本局锁内持有可信前缀；SQL/fold/模型异常原样向上传播。
    外层事务使 update_game_cache 失败也回滚 append_events 的全部写入。
    """
    updated = state
    for event in events:
        updated = apply(updated, event)
    raw = [event.model_dump(mode="json") for event in events]
    with transaction(connection):
        append_events(connection, state.created.game_id, raw, request=request)
        update_game_cache(connection, state.created.game_id, _cache(updated))
    return updated


def _cache(state: GameState) -> GameCache:
    result = None
    finished_at = None
    if state.result is not None:
        result = state.result.payload.model_dump(mode="json")
        finished_at = state.result.ts
    return GameCache.model_validate(
        {
            "status": state.status.value,
            "result": result,
            "started_at": state.created.ts,
            "finished_at": finished_at,
        }
    )
