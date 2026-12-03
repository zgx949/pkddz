"""跨sidecar/SQLite非原子桥的每个真实提交边界故障。"""

import pytest
from pydantic import TypeAdapter
from tests.show.showmatch_fixtures import BidTable

from pkddz.engine import Event
from pkddz.engine.bidding import bid_game, bid_observation
from pkddz.server.showmatch import showmatch_bridge
from pkddz.server.showmatch.live.showmatch_runtime import ShowmatchClock, ShowmatchGame
from pkddz.store import open_database, read_events, read_game, showmatch


def locked(tmp_path):
    table = BidTable(tmp_path / "bid.json")
    for action in ("call", "rob", "no_rob", "no_rob"):
        state = table.game.state
        assert table.game.submit(
            state.actor_seat,
            {
                "decision_id": state.decision_id,
                "request_id": f"r{state.decision_id}",
                "action": action,
            },
            table.stamp(),
        )["ok"]
    game = ShowmatchGame(
        table.owner, ShowmatchClock(table.clock, lambda: table.stamp().ts)
    )
    return table, game


def inject(monkeypatch, point):
    if point == "before_prepared":
        monkeypatch.setattr(bid_game.BidBoundary, "prepare_play", fault)
    elif point in ("before_create", "before_commit"):
        symbol = "create_game"
        if point == "before_commit":
            symbol = "append_events"
        monkeypatch.setattr(showmatch_bridge, symbol, fault)
    elif point == "after_commit":
        monkeypatch.setattr(showmatch_bridge, "read_game", fault)
    elif point == "before_attached":
        monkeypatch.setattr(bid_game.BidBoundary, "attach_play", fault)
    elif point == "after_attached":
        original = bid_game.BidBoundary.attach_play

        def fail_after(self, *args):
            original(self, *args)
            raise OSError("synthetic after attached")

        monkeypatch.setattr(bid_game.BidBoundary, "attach_play", fail_after)


def fault(*_args, **_kwargs):
    raise OSError("synthetic bridge boundary")


@pytest.mark.parametrize(
    "point",
    [
        "before_prepared",
        "before_create",
        "before_commit",
        "after_commit",
        "before_attached",
        "after_attached",
    ],
)
def test_bridge_preserves_exact_durable_prefix_and_never_repairs(
    tmp_path, monkeypatch, point
):
    table, game = locked(tmp_path)
    connection = open_database(tmp_path / "play.sqlite")
    try:
        inject(monkeypatch, point)
        with pytest.raises(OSError):
            showmatch_bridge.attach_play(game, connection)
        actual = read_game(connection, game.game_id)
        state = game.bid.state
        assert (state.prepared is None) == (point == "before_prepared")
        assert state.attached == (point == "after_attached")
        assert (actual is None) == (
            point in ("before_prepared", "before_create", "before_commit")
        )
        before = table.owner.path.read_bytes()
        assert showmatch.read_showmatch_journal(table.owner.path) == table.owner.journal
        assert table.owner.path.read_bytes() == before
        if actual is not None:
            assert (
                actual.seat_map["0"]
                == state.header.roster[state.landlord_physical_seat].participant_id
            )
    finally:
        connection.close()
        table.close()


def test_prepared_stamp_matches_canonical_sql_and_attached_verifies(tmp_path):
    table, game = locked(tmp_path)
    connection = open_database(tmp_path / "play.sqlite")
    try:
        table.clock.advance(23)
        showmatch_bridge.attach_play(game, connection)
        actual = read_game(connection, game.game_id)
        events = TypeAdapter(tuple[Event, ...]).validate_python(
            read_events(connection, game.game_id)
        )
        prepared = next(r for r in game.bid.state.records if r.type == "PlayPrepared")
        assert all(
            e.ts == prepared.ts and e.game_clock_ms == prepared.game_clock_ms
            for e in events
        )
        assert bid_observation.verify_play(game.bid.state, actual, events) == "attached"
        assert (
            game.bid.state.engine_to_physical[0] != table.game.state.header.first_caller
        )
    finally:
        connection.close()
        table.close()
