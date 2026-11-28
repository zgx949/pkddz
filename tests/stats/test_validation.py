from dataclasses import replace

import pytest
from stats_fixtures import call, finish_all, finish_game, initialize, snapshots

from pkddz.engine import GameCreated, TurnStarted
from pkddz.stats.scoreboard import StatsError, build_scoreboard, snapshot_game
from pkddz.store import append_llm_call, list_games, read_events, read_llm_calls


@pytest.fixture
def completed(connection):
    initialize(connection, count=1)
    finish_all(connection)
    return snapshots(connection)


@pytest.mark.parametrize(
    "field", ["status", "result", "seat_map", "deal_id", "perm_idx"]
)
def test_contradictory_cache_and_metadata(completed, field):
    changes = {
        "status": "FINISHED",
        "result": None,
        "seat_map": {"0": "z", "1": "b", "2": "c"},
        "deal_id": "different",
        "perm_idx": 5,
    }
    first = completed[0]
    game = first.game.model_copy(update={field: changes[field]})
    completed[0] = replace(first, game=game)
    with pytest.raises(StatsError, match=r"矛盾|重复"):
        build_scoreboard(completed, "main")


def test_nonofficial_score_is_not_used_even_if_cache_agrees(completed):
    first = completed[0]
    payload = first.events[-1].payload.model_copy(update={"scores": (4, -2, -2)})
    terminal = first.events[-1].model_copy(update={"payload": payload})
    game = first.game.model_copy(update={"result": payload.model_dump(mode="json")})
    completed[0] = replace(first, game=game, events=(*first.events[:-1], terminal))
    with pytest.raises(StatsError, match="正式赛"):
        build_scoreboard(completed, "main")


def test_duplicate_or_out_of_order_events_fail(completed):
    first = completed[0]
    completed[0] = replace(first, events=(*first.events, first.events[-1]))
    with pytest.raises(StatsError, match="无效事件"):
        build_scoreboard(completed, "main")


def test_mismatched_rotation_mapping_fails(completed):
    first = completed[1]
    created = first.events[0]
    seats = {"0": "c", "1": "a", "2": "b"}
    payload = created.payload.model_copy(update={"seat_map": seats})
    events = (created.model_copy(update={"payload": payload}), *first.events[1:2])
    game = first.game.model_copy(
        update={"seat_map": seats, "status": "DEALT", "result": None}
    )
    completed[1] = replace(first, game=game, events=events, calls=())
    with pytest.raises(StatsError, match="轮座映射"):
        build_scoreboard(completed, "main")


def test_clock_regression_rejected(completed):
    first = completed[0]
    events = list(first.events)
    events[-1] = events[-1].model_copy(update={"game_clock_ms": 9})
    completed[0] = replace(first, events=tuple(events))
    with pytest.raises(StatsError, match="比赛时钟倒退"):
        build_scoreboard(completed, "main")


@pytest.mark.parametrize(
    "mutation", ["duplicate", "missing_id", "agent", "game", "turn"]
)
def test_bad_call_evidence_is_not_summed(completed, mutation):
    first = completed[0]
    call_record = first.calls[0]
    updates = {
        "missing_id": {"id": None},
        "agent": {"agent_id": "elsewhere"},
        "game": {"game_id": "elsewhere"},
        "turn": {"turn_id": 999},
        "duplicate": {},
    }
    calls = (call_record.model_copy(update=updates[mutation]), *first.calls[1:])
    if mutation == "duplicate":
        calls = (*calls, call_record)
    completed[0] = replace(first, calls=calls)
    with pytest.raises(StatsError, match="调用日志"):
        build_scoreboard(completed, "main")


def test_calls_do_not_change_decision_denominator(connection, completed):
    game = list_games(connection)[0]
    append_llm_call(connection, call(game, 1, 0))
    before = build_scoreboard(completed, "main")
    after = build_scoreboard(snapshots(connection), "main")
    first = next(row for row in before.rows if row.agent_id == "a")
    second = next(row for row in after.rows if row.agent_id == "a")
    assert first.decisions == second.decisions
    assert first.average_decision_ms == second.average_decision_ms
    assert second.usage.calls == first.usage.calls + 1


def test_missing_usage_is_unknown_even_for_completed_bot_like_games(connection):
    initialize(connection, count=1)
    for game in list_games(connection):
        finish_game(connection, game, landlord_wins=True, usage=False)
    board = build_scoreboard(snapshots(connection), "main")
    assert all(
        row.usage.cost_usd is None and not row.usage.complete for row in board.rows
    )


def test_compatibility_zero_does_not_prove_known_zero(completed):
    zero = (
        completed[0]
        .calls[0]
        .model_copy(update={"input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0})
    )
    completed[0] = replace(completed[0], calls=(zero,))
    board = build_scoreboard(completed, "main")
    assert all(
        not row.usage.complete and row.usage.exact_cost_usd is None
        for row in board.rows
    )


def test_created_but_undealt_slot_is_incomplete_not_contradictory(completed):
    first = completed[0]
    created = first.events[0]
    assert isinstance(created, GameCreated)
    game = first.game.model_copy(update={"status": "CREATED", "result": None})
    completed[0] = replace(first, game=game, events=(created,), calls=())
    board = build_scoreboard(completed, "main")
    assert board.included_deals == ()


def test_invalid_raw_event_fields_rejected_at_adapter(connection):
    initialize(connection, count=1)
    game = list_games(connection)[0]
    events = read_events(connection, game.id)
    events[0]["payload"]["invented"] = "not frozen"
    with pytest.raises(ValueError, match="invented"):
        snapshot_game(game, events, read_llm_calls(connection, game.id))


def test_pauses_excluded_by_competition_clock(completed):
    first = completed[0]
    started = next(event for event in first.events if isinstance(event, TurnStarted))
    # 墙钟大幅变化不能影响 game_clock_ms 的整回合差值。
    shifted = started.model_copy(update={"ts": "2026-11-28T12:00:00Z"})
    events = tuple(replace_event(event, started, shifted) for event in first.events)
    original = build_scoreboard(completed, "main")
    completed[0] = replace(first, events=events)
    assert build_scoreboard(completed, "main") == original


def replace_event(event, target, replacement):
    if event == target:
        return replacement
    return event


def swap_farmer_hands(snapshot):
    dealt = snapshot.events[1]
    hands = dealt.payload.hands
    payload = dealt.payload.model_copy(update={"hands": (hands[0], hands[2], hands[1])})
    changed = dealt.model_copy(update={"payload": payload})
    return replace(snapshot, events=(snapshot.events[0], changed, *snapshot.events[2:]))


def test_same_deal_rotation_must_have_same_cards(completed):
    completed[0] = swap_farmer_hands(completed[0])
    with pytest.raises(StatsError, match="牌或规则矛盾"):
        build_scoreboard(completed, "main")


def test_cross_track_same_identity_must_have_same_cards(connection):
    initialize(connection, count=1)
    initialize(connection, track="other", count=1)
    finish_all(connection)
    finish_all(connection, track="other")
    inputs = [swap_if_other(item) for item in snapshots(connection)]
    with pytest.raises(StatsError, match="跨赛道同牌"):
        build_scoreboard(inputs, "main", compare_with="other")


def swap_if_other(snapshot):
    if snapshot.game.track_id == "other":
        return swap_farmer_hands(snapshot)
    return snapshot


def test_duplicate_agents_never_form_a_complete_rotation(completed):
    first = completed[0]
    game = first.game.model_copy(update={"seat_map": {"0": "a", "1": "a", "2": "c"}})
    completed[0] = replace(first, game=game)
    with pytest.raises(StatsError, match="不同选手"):
        build_scoreboard(completed, "main")


def test_call_ids_cannot_be_reused_across_games(completed):
    first, second = completed[:2]
    changed = second.calls[0].model_copy(update={"id": first.calls[0].id})
    completed[1] = replace(second, calls=(changed, *second.calls[1:]))
    with pytest.raises(StatsError, match="跨局重复"):
        build_scoreboard(completed, "main")


def test_track_with_inconsistent_agents_fails(completed):
    first = completed[0]
    seats = {"0": "other", "1": "b", "2": "c"}
    created = first.events[0]
    payload = created.payload.model_copy(update={"seat_map": seats})
    changed = created.model_copy(update={"payload": payload})
    game = first.game.model_copy(
        update={"seat_map": seats, "status": "DEALT", "result": None}
    )
    completed[0] = replace(
        first, game=game, events=(changed, first.events[1]), calls=()
    )
    with pytest.raises(StatsError, match="名单不一致"):
        build_scoreboard(completed, "main")


def test_equal_scores_sort_by_agent_id(connection):
    initialize(connection, count=1)
    for game in list_games(connection):
        finish_game(connection, game, landlord_wins=True, usage=False)
    board = build_scoreboard(snapshots(connection)[::-1], "main")
    assert [row.total_score for row in board.rows] == [0, 0, 0]
    assert [row.agent_id for row in board.rows] == ["a", "b", "c"]
