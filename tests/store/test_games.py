import sqlite3

import pytest
from store_fixtures import event, game

from pkddz.store import (
    GameCache,
    StoreError,
    append_events,
    create_game,
    list_games,
    open_database,
    read_events,
    read_game,
    transaction,
    update_game_cache,
)


def test_game_metadata_and_status_cache_survive_reopen(database, tmp_path):
    append_events(database, "g", [event()])
    cache = GameCache(
        status="FORFEITED",
        result={"scores": [-2, 1, 1]},
        started_at="2026-11-28T00:00:00Z",
        finished_at="2026-11-28T00:02:00Z",
    )
    update_game_cache(database, "g", cache)
    database.close()
    reopened = open_database(tmp_path / "store.sqlite")
    try:
        restored = read_game(reopened, "g")
        assert restored.track_id == "track"
        assert restored.deal_id == "deal"
        assert restored.perm_idx == 0
        assert restored.seat_map == {"0": "a", "1": "b", "2": "c"}
        assert restored.status == "FORFEITED"
        assert restored.result == {"scores": [-2, 1, 1]}
        assert restored.finished_at == "2026-11-28T00:02:00Z"
        assert read_events(reopened, "g") == [event()]
        assert read_game(reopened, "unknown") is None
    finally:
        reopened.close()


def test_recovery_scan_selects_active_games_in_stable_order(database):
    create_game(database, game("suspended"))
    create_game(database, game("finished"))
    update_game_cache(database, "g", GameCache(status="PLAYING"))
    update_game_cache(database, "suspended", GameCache(status="SUSPENDED"))
    update_game_cache(database, "finished", GameCache(status="FINISHED"))
    assert [item.id for item in list_games(database)] == ["finished", "g", "suspended"]
    assert [
        item.id for item in list_games(database, statuses=("PLAYING", "SUSPENDED"))
    ] == [
        "g",
        "suspended",
    ]


def test_duplicate_game_does_not_replace_or_erase_events(database):
    append_events(database, "g", [event()])
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
        create_game(database, game())
    assert read_game(database, "g") == game()
    assert read_events(database, "g") == [event()]


def test_cache_and_events_can_commit_as_one_transaction(database):
    with pytest.raises(RuntimeError, match="failure"), transaction(database):
        append_events(database, "g", [event()])
        update_game_cache(database, "g", GameCache(status="PLAYING"))
        raise RuntimeError("failure")
    assert read_game(database, "g").status == "CREATED"
    assert read_events(database, "g") == []


def test_unknown_game_cache_update_does_not_create_phantom_game(database):
    with pytest.raises(StoreError, match="不存在"):
        update_game_cache(database, "missing", GameCache(status="PLAYING"))
    assert read_game(database, "missing") is None
