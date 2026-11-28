from dataclasses import replace

import pytest
from stats_fixtures import finish_all, initialize, snapshots

from pkddz.stats.scoreboard import GameSnapshot, StatsError, build_scoreboard
from pkddz.store import GameRecord, create_game


def test_two_deals_hand_calculation(connection):
    identity = initialize(connection)
    finish_all(connection)
    inputs = snapshots(connection)
    board = build_scoreboard(inputs, "main")
    assert [row.agent_id for row in board.rows] == ["b", "a", "c"]
    assert board.included_deals == (
        (identity, f"{identity}:0"),
        (identity, f"{identity}:1"),
    )
    expected = {
        "a": (2, 1 / 6, 2, 4, 6, 20, 60, 12, 0.75, (-2 / 3, 1)),
        "b": (8, 2 / 3, 3, 2, 5, 16, 50, 10, 0.625, (0, 4 / 3)),
        "c": (-10, -5 / 6, 0, 6, 6, 160 / 6, 60, 12, 0.75, (-1, -2 / 3)),
    }
    for row in board.rows:
        check_row(row, expected[row.agent_id])
    assert build_scoreboard(list(reversed(inputs)), "main") == board
    assert snapshots(connection) == inputs


def check_row(row, expected):
    score, mean, wins, faults, decisions, delay, tokens, output, cost, interval = (
        expected
    )
    assert (row.total_score, row.games, row.mean_score) == (score, 12, mean)
    assert (row.landlord.wins, row.landlord.games, row.landlord.rate) == (
        wins,
        4,
        wins / 4,
    )
    assert (row.forfeits, row.decisions, row.average_decision_ms) == (
        faults,
        decisions,
        delay,
    )
    assert (row.usage.input_tokens, row.usage.output_tokens, row.usage.cost_usd) == (
        tokens,
        output,
        cost,
    )
    assert row.completed_deals == 2
    assert not row.usage.complete
    assert row.usage.exact_cost_usd is None
    assert (row.confidence.lower, row.confidence.upper) == interval
    assert row.confidence.resamples == 5000


def test_teammate_rates(connection):
    initialize(connection)
    finish_all(connection)
    board = build_scoreboard(snapshots(connection), "main")
    expected = {
        "a": {"b": 1, "c": 0.25},
        "b": {"a": 1, "c": 0.5},
        "c": {"a": 0.25, "b": 0.5},
    }
    for row in board.rows:
        assert_rates(row, expected[row.agent_id])


def assert_rates(row, expected):
    assert {entry.teammate_id: entry.result.rate for entry in row.farmers} == expected
    assert all(entry.result.games == 4 for entry in row.farmers)


def test_incomplete_deal_excluded_with_diagnostic(connection):
    identity = initialize(connection)
    finish_all(connection)
    inputs = snapshots(connection)[:-1]
    board = build_scoreboard(inputs, "main")
    assert board.included_deals == ((identity, f"{identity}:0"),)
    assert [row.total_score for row in board.rows] == [6, 0, -6]
    assert all(row.games == 6 and row.completed_deals == 1 for row in board.rows)
    assert any(
        item.code == "INCOMPLETE_ROTATION" and "missing_perm_idx=[5]" in item.detail
        for item in board.diagnostics
    )


def test_unfinished_rotation_has_no_ranking_sample(connection):
    initialize(connection)
    board = build_scoreboard(snapshots(connection), "main")
    assert board.included_deals == ()
    for row in board.rows:
        assert_empty(row)
    assert any(item.code == "NO_COMPLETE_DEALS" for item in board.diagnostics)


def assert_empty(row):
    assert row.total_score == row.games == row.completed_deals == 0
    assert row.mean_score is row.landlord.rate is row.average_decision_ms is None
    assert row.confidence is row.usage.cost_usd is None
    assert row.usage.input_tokens is row.usage.output_tokens is None


def test_missing_events_placeholder_is_diagnosed(connection):
    initialize(connection, count=1)
    record = GameRecord(
        id="placeholder",
        track_id="main",
        deal_id="pending",
        perm_idx=0,
        seat_map={"0": "a", "1": "b", "2": "c"},
    )
    create_game(connection, record)
    board = build_scoreboard(snapshots(connection), "main")
    assert any(
        item.deal_id == "pending" and "unfinished_perm_idx=[0]" in item.detail
        for item in board.diagnostics
    )


def test_no_games_fails_loudly():
    with pytest.raises(StatsError, match="没有比赛元数据"):
        build_scoreboard([], "absent")


def test_cross_track_uses_only_common_complete_deals(connection):
    identity = initialize(connection)
    initialize(connection, track="other")
    finish_all(connection)
    finish_all(connection, track="other")
    inputs = [item for item in snapshots(connection) if item.game.id != "other-1-5"]
    board = build_scoreboard(inputs, "main", compare_with="other")
    reverse = build_scoreboard(inputs, "other", compare_with="main")
    assert (
        board.included_deals == reverse.included_deals == ((identity, f"{identity}:0"),)
    )
    assert [row.total_score for row in board.rows] == [6, 0, -6]
    assert any(item.code == "NOT_COMMON" for item in board.diagnostics)


def test_empty_cross_track_intersection(connection):
    initialize(connection)
    initialize(connection, track="other")
    finish_all(connection)
    board = build_scoreboard(snapshots(connection), "main", compare_with="other")
    assert board.included_deals == ()
    assert all(row.confidence is None for row in board.rows)


def test_input_snapshot_copies_mutable_store_metadata(connection):
    initialize(connection, count=1)
    inputs = snapshots(connection)
    original = inputs[0]
    copied = original.game.model_copy(deep=True)
    copied.seat_map["0"] = "changed"
    assert original.game.seat_map["0"] == "a"


def test_duplicate_game_or_slot_fails(connection):
    initialize(connection, count=1)
    finish_all(connection)
    inputs = snapshots(connection)
    with pytest.raises(StatsError, match="重复 game_id"):
        build_scoreboard([*inputs, inputs[0]], "main")
    game = inputs[0].game.model_copy(update={"id": "another"})
    with pytest.raises(StatsError, match="重复 track/deal/perm_idx"):
        build_scoreboard([*inputs, replace(inputs[0], game=game)], "main")


def test_finished_without_events_fails(connection):
    initialize(connection, count=1)
    finish_all(connection)
    inputs = snapshots(connection)
    inputs[0] = GameSnapshot(inputs[0].game, ())
    with pytest.raises(StatsError, match="缺事件"):
        build_scoreboard(inputs, "main")
