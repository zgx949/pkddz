"""server 层普通 Arena 原建局事实的等价抽取。"""

from collections.abc import Callable
from dataclasses import dataclass

from pkddz.engine import fold
from pkddz.server.arena.arena_config import Players, _created, _dealt
from pkddz.server.runtime.runtime_registry import RuntimeRegistry
from pkddz.store import (
    GameCache,
    GameRecord,
    append_events,
    create_game,
    transaction,
    update_game_cache,
)
from pkddz.tournament import create_dealset, dealset_id


@dataclass(frozen=True)
class ArenaFacts:
    """只包装原函数的五个可信输入，不另建引擎或连接。"""

    registry: RuntimeRegistry
    game_id: str
    players: Players
    seed: int
    utc: Callable[[], str]


def create_arena_facts(request: ArenaFacts) -> None:
    """原 Arena 建局事务的等价抽叶，不改变任何事实或缓存。"""
    game_id, players, seed = request.game_id, request.players, request.seed
    dealset = create_dealset(str(seed), 1)
    identity = dealset_id(dealset)
    seats = {str(index): f"arena-{index}-{kind}" for index, kind in enumerate(players)}
    created = _created(game_id, seats, identity, request.utc())
    dealt = _dealt(created, dealset.deals[0])
    fold((created, dealt))
    connection = request.registry.database.connection
    with transaction(connection):
        create_game(
            connection,
            GameRecord(
                id=game_id,
                track_id="arena",
                deal_id=identity + ":0",
                perm_idx=0,
                seat_map=seats,
            ),
        )
        append_events(
            connection,
            game_id,
            [created.model_dump(mode="json"), dealt.model_dump(mode="json")],
        )
        update_game_cache(
            connection, game_id, GameCache(status="DEALT", started_at=created.ts)
        )
