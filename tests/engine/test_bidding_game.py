"""S1 幂等、预算、暂停和真实 SQLite/GameEngine 摘要桥故障矩阵。"""

from collections import Counter

import pytest
from pydantic import TypeAdapter
from test_bidding_state import STAMP, actions, boundary, submit

from pkddz.agents import BotClock, BotDriver, greedy_bot
from pkddz.core import RANK_SYMBOLS, CardId, card_id_to_rank
from pkddz.engine import Budget, Event, ExecutionContext, GameEngine, GameStatus
from pkddz.engine.bidding import bid_events as ev
from pkddz.engine.bidding.bid_observation import (
    canonical_play,
    show_result,
    verify_play,
)
from pkddz.engine.bidding.bid_reducer import fold_bid
from pkddz.store import (
    GameCache,
    append_events,
    create_game,
    open_database,
    read_events,
    read_game,
    showmatch,
    transaction,
    update_game_cache,
)
from pkddz.tournament import create_dealset

EVENT = TypeAdapter(Event)


def read_play(connection):
    return tuple(
        EVENT.validate_python(raw) for raw in read_events(connection, "show1-s1")
    )


def persist_play(connection, facts, fail=None):
    with transaction(connection):
        if fail == "before_create":
            raise RuntimeError("injected before_create")
        create_game(connection, facts.game)
        if fail == "after_create":
            raise RuntimeError("injected after_create")
        append_events(
            connection,
            facts.game.id,
            [item.model_dump(mode="json") for item in facts.events],
        )
        if fail == "after_events":
            raise RuntimeError("injected after_events")
        update_game_cache(
            connection, facts.game.id, GameCache(status="DEALT", started_at=STAMP.ts)
        )
        if fail == "before_commit":
            raise RuntimeError("injected before_commit")


def locked(tmp_path, seed="s1"):
    owner, game = boundary(tmp_path, seed)
    actions(game, "call no_rob no_rob")
    return owner, game


def test_replay_conflict_cross_seat_and_terminal(tmp_path):
    owner, game = boundary(tmp_path)
    seat = game.state.actor_seat
    raw = {"decision_id": 1, "request_id": "stable", "action": "call"}
    first = game.submit(seat, raw, STAMP)
    seq = len(game.state.records)
    assert game.submit(seat, raw, STAMP) == first
    assert len(game.state.records) == seq
    assert game.submit((seat + 1) % 3, raw, STAMP)["error_code"] == "REQUEST_CONFLICT"
    assert (
        game.submit(seat, dict(raw, action="no_call"), STAMP)["error_code"]
        == "REQUEST_CONFLICT"
    )
    game.suspend(STAMP)
    assert game.submit(seat, raw, STAMP) == first
    game.stop(STAMP)
    assert game.submit(seat, raw, STAMP) == first
    first["ok"] = False
    assert game.submit(seat, raw, STAMP)["ok"] is True
    owner.close()


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"action": "no_rob"}, "ILLEGAL_BID_ACTION"),
        ({"decision_id": 9}, "STALE_DECISION"),
        ({"decision_id": True}, "INPUT_VALIDATION"),
        ({"action": 3}, "INPUT_VALIDATION"),
        ({"seed": "forbidden"}, "INPUT_VALIDATION"),
    ],
)
def test_failed_submit_is_durable_idempotent_and_consumes_one(tmp_path, change, error):
    owner, game = boundary(tmp_path)
    raw = dict({"decision_id": 1, "request_id": "bad", "action": "call"}, **change)
    seat = game.state.actor_seat
    response = game.submit(seat, raw, STAMP)
    assert response["error_code"] == error
    assert game.state.decision_id == 1 and game.state.budget.submits_left == 1
    assert game.submit(seat, raw, STAMP) == response
    assert game.state.budget.submits_left == 1
    assert showmatch.read_showmatch_journal(owner.path).request_cache[0].record_seq == 3
    owner.close()


def test_budget_queries_invalid_submits_and_timeout_do_not_forfeit(tmp_path):
    owner, game = boundary(tmp_path)
    seat = game.state.actor_seat
    with pytest.raises(ValueError):
        game.query((seat + 1) % 3, "get_bid_rules", STAMP)
    for _ in range(16):
        game.query(seat, "get_bid_rules", STAMP)
    with pytest.raises(ValueError):
        game.query(seat, "get_bid_rules", STAMP)
    assert game.state.budget.queries_left == 0
    assert submit(game, "no_rob", request_id="bad1")["attempts_left"] == 1
    assert submit(game, "no_rob", request_id="bad2")["attempts_left"] == 0
    assert game.state.status == "STOPPED"
    assert not any(record.type == "GameForfeited" for record in game.state.records)
    owner.close()


@pytest.mark.parametrize("trace", ["", "call", "call rob no_rob", "call no_rob no_rob"])
def test_pause_resume_retains_phase_decision_and_budget(tmp_path, trace):
    owner, game = boundary(tmp_path)
    actions(game, trace)
    before = game.state
    stamp = ev.Stamp(ts=STAMP.ts, game_clock_ms=100)
    paused = game.suspend(stamp)
    assert paused.status == "SUSPENDED" and paused.phase == before.phase
    assert paused.decision_id == before.decision_id
    with pytest.raises(ValueError):
        game.resume(stamp, spending_blocked=True)
    with pytest.raises(ValueError):
        game.resume(stamp, pending_audit=True)
    resumed = game.resume(stamp)
    assert resumed.status == before.status and resumed.phase == before.phase
    assert resumed.budget == paused.budget
    if resumed.budget is not None:
        assert resumed.budget.time_left_ms == 119900
    owner.close()


def test_zero_budget_resume_and_late_clock_rejected(tmp_path):
    owner, game = boundary(tmp_path)
    late = ev.Stamp(ts=STAMP.ts, game_clock_ms=120000)
    assert submit(game, "call", stamp=late)["error_code"] == "BUDGET_BLOCKED"
    game.suspend(late)
    with pytest.raises(ValueError):
        game.resume(late)
    with pytest.raises(ValueError):
        game.resume(ev.Stamp(ts=STAMP.ts, game_clock_ms=120001))
    owner.close()


def test_query_response_budget_includes_the_current_query(tmp_path):
    owner, game = boundary(tmp_path)
    response = showmatch.thaw_json(
        game.query(game.state.actor_seat, "get_bid_observation", STAMP)
    )
    assert response["budget"]["queries_left"] == 15
    assert response["budget"] == game.state.budget.model_dump(mode="json")
    owner.close()


@pytest.mark.parametrize(
    "fail", ["before_create", "after_create", "after_events", "before_commit"]
)
def test_prepared_db_failure_keeps_facts_without_duplicate_or_get_repair(
    tmp_path, fail
):
    owner, game = locked(tmp_path)
    game.prepare_play(STAMP)
    facts = canonical_play(game.state, STAMP)
    connection = open_database(tmp_path / "play.sqlite")
    with pytest.raises(RuntimeError, match="injected"):
        persist_play(connection, facts, fail)
    assert read_game(connection, facts.game.id) is None
    old = owner.path.read_bytes()
    readonly = fold_bid(showmatch.read_showmatch_journal(owner.path).records)
    assert verify_play(readonly, None, ()) == "not_created"
    assert owner.path.read_bytes() == old
    connection.close()
    owner.close()


@pytest.mark.parametrize("landlord_offset", [0, 1, 2])
async def test_all_physical_mappings_and_real_gameengine_start(
    tmp_path, landlord_offset
):
    owner, game = boundary(tmp_path)
    trace = "no_call " * landlord_offset + "call " + "no_rob " * (2 - landlord_offset)
    actions(game, trace)
    physical = (game.state.header.first_caller + landlord_offset) % 3
    game.prepare_play(STAMP)
    facts = canonical_play(game.state, STAMP)
    connection = open_database(tmp_path / "play.sqlite")
    persist_play(connection, facts)
    assert (
        verify_play(
            game.state, read_game(connection, facts.game.id), read_play(connection)
        )
        == "bridge_unconfirmed"
    )
    assert tuple(facts.game.seat_map.values()) == tuple(
        f"actor-{(physical + seat) % 3}" for seat in range(3)
    )
    assert set(facts.events[1].payload.hands[0]) == set(
        (*game.state.hands[physical], *game.state.bottom)
    )
    game.attach_play(read_game(connection, facts.game.id), read_play(connection), STAMP)
    await finish_offline_play(connection, facts, game, physical)
    connection.close()
    owner.close()


def test_attached_atomic_failure_retains_committed_db(tmp_path, monkeypatch):
    owner, game = locked(tmp_path)
    game.prepare_play(STAMP)
    facts = canonical_play(game.state, STAMP)
    connection = open_database(tmp_path / "play.sqlite")
    persist_play(connection, facts)
    before = owner.path.read_bytes()
    monkeypatch.setattr(showmatch.os, "replace", fail_replace)
    with pytest.raises(OSError):
        game.attach_play(
            read_game(connection, facts.game.id), read_play(connection), STAMP
        )
    assert owner.path.read_bytes() == before
    readonly = fold_bid(showmatch.read_showmatch_journal(owner.path).records)
    assert (
        verify_play(
            readonly, read_game(connection, facts.game.id), read_play(connection)
        )
        == "bridge_unconfirmed"
    )
    assert connection.execute("SELECT COUNT(*) FROM games").fetchone()[0] == 1
    with pytest.raises(ValueError):
        game.attach_play(
            read_game(connection, facts.game.id), read_play(connection), STAMP
        )
    connection.close()


def fail_replace(*_args, **_kwargs):
    raise OSError("injected replace")


def test_prepared_atomic_failure_cannot_create_canonical_game(tmp_path, monkeypatch):
    owner, game = locked(tmp_path)
    before = owner.path.read_bytes()
    monkeypatch.setattr(showmatch.os, "replace", fail_replace)
    with pytest.raises(OSError):
        game.prepare_play(STAMP)
    readonly = fold_bid(showmatch.read_showmatch_journal(owner.path).records)
    assert readonly.prepared is None and readonly.status == "LOCKED"
    assert owner.path.read_bytes() == before
    assert list(tmp_path.glob("*.sqlite")) == []


def scoring_seed():
    for number in range(500):
        seed = f"scoring-{number}"
        if ev.first_caller(seed) == 2 and has_bomb(seed):
            return seed
    raise AssertionError("no offline fixture seed")


def has_bomb(seed):
    deal = create_dealset(seed, 3).deals[0]
    counts = Counter(
        card_id_to_rank(CardId(card)) for card in (*deal.hands[2], *deal.bottom)
    )
    return list(counts.values()).count(4) == 1


def context(_state):
    return ExecutionContext(
        ts=STAMP.ts,
        game_clock_ms=0,
        deadline_ms=120000,
        budget=Budget(time_left_ms=120000, queries_left=16, submits_left=2),
    )


async def landlord_spring(engine):
    await engine.start()
    ranks = Counter(card_id_to_rank(CardId(card)) for card in engine.state.hands[0])
    bomb = next(rank for rank, count in ranks.items() if count == 4)
    first = True
    while engine.state.status == GameStatus.PLAYING:
        text = "PASS"
        if engine.state.next_seat == 0:
            text = RANK_SYMBOLS[card_id_to_rank(CardId(engine.state.hands[0][0]))]
            if first:
                text, first = RANK_SYMBOLS[bomb] * 4, False
        result = await engine.submit(
            engine.state.next_seat,
            engine.state.turn.payload.turn_id,
            f"play-{engine.state.turn.payload.turn_id}",
            text,
        )
        assert result.response["ok"]


async def test_l2_rob2_bomb1_real_spring_and_forfeit_null(tmp_path):
    owner, game = boundary(tmp_path, scoring_seed())
    actions(game, "call rob no_rob rob")
    assert game.state.landlord_physical_seat == 2 and game.state.rob_count == 2
    game.prepare_play(STAMP)
    facts = canonical_play(game.state, STAMP)
    connection = open_database(tmp_path / "play.sqlite")
    persist_play(connection, facts)
    game.attach_play(read_game(connection, facts.game.id), read_play(connection), STAMP)
    with pytest.raises(ValueError):
        game.finish(read_game(connection, facts.game.id), read_play(connection), STAMP)
    await landlord_spring(GameEngine(connection, facts.game.id, context))
    result = show_result(game.state, read_play(connection))
    assert result.show_scores == (-16, -16, 32) and result.show_multiplier == 16
    assert result.official_scores_engine == (2, -1, -1)
    assert result.show_factors.bombs == 1 and result.show_factors.spring
    game.finish(read_game(connection, facts.game.id), read_play(connection), STAMP)
    connection.close()
    owner.close()


async def test_real_forfeit_keeps_official_only(tmp_path):
    owner, game = locked(tmp_path)
    game.prepare_play(STAMP)
    facts = canonical_play(game.state, STAMP)
    connection = open_database(tmp_path / "play.sqlite")
    persist_play(connection, facts)
    game.attach_play(read_game(connection, facts.game.id), read_play(connection), STAMP)
    engine = GameEngine(connection, facts.game.id, context)
    await engine.start()
    await engine.fault(1, engine.state.next_seat, "timeout")
    result = show_result(game.state, read_play(connection))
    assert result.show_scores is None and result.show_factors is None
    assert result.show_multiplier is None and result.termination == "forfeited"
    game.finish(read_game(connection, facts.game.id), read_play(connection), STAMP)
    connection.close()
    owner.close()


async def finish_offline_play(connection, facts, game, physical):
    driver = BotDriver(
        connection,
        facts.game.id,
        BotClock(lambda: 0, lambda: STAMP.ts, lambda _ms: None),
    )
    await driver.engine.start()
    assert driver.engine.state.next_seat == 0
    assert driver.engine.state.created.payload.seat_map["0"] == f"actor-{physical}"
    while driver.engine.state.status == GameStatus.PLAYING:
        await driver.step(greedy_bot)
    game.finish(read_game(connection, facts.game.id), read_play(connection), STAMP)
    assert (
        verify_play(
            game.state, read_game(connection, facts.game.id), read_play(connection)
        )
        == "attached"
    )
    assert sum(show_result(game.state, read_play(connection)).show_scores) == 0
