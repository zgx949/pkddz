"""server 层跨文件非原子桥；仅复用 S1 摘要与公开 store 事务。"""

import sqlite3

from pydantic import TypeAdapter

from pkddz.engine import Event, bid_events, bid_observation
from pkddz.server.showmatch.live.showmatch_runtime import ShowmatchGame
from pkddz.store import append_events, create_game, read_events, read_game, transaction

_EVENTS = TypeAdapter(tuple[Event, ...])


def attach_play(game: ShowmatchGame, connection: sqlite3.Connection) -> None:
    """只执行一次；不确定失败禁止自动重建或补写 Attached。"""
    state = game.bid.prepare_play(game.stamp())
    prepared = next(record for record in state.records if record.type == "PlayPrepared")
    stamp = bid_events.Stamp(ts=prepared.ts, game_clock_ms=prepared.game_clock_ms)
    facts = bid_observation.canonical_play(state, stamp)
    with transaction(connection):
        create_game(connection, facts.game)
        append_events(
            connection,
            game.game_id,
            [event.model_dump(mode="json") for event in facts.events],
        )
    actual = read_game(connection, game.game_id)
    events = _EVENTS.validate_python(read_events(connection, game.game_id))
    if (
        actual is None
        or bid_observation.verify_play(game.bid.state, actual, events)
        != "bridge_unconfirmed"
    ):
        raise ValueError("PlayPrepared bridge unconfirmed")
    game.bid.attach_play(actual, events, game.stamp())
