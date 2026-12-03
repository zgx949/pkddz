"""累计演出时钟与原始预算时钟分域，覆盖真实 SQL 回滚和独立局。"""

import sqlite3

import pytest
from tests.server.runtime.control_support import ControlHarness, response, submit
from tests.server.runtime.runtime_support import RuntimeHarness

from pkddz.agents import (
    DriverPolicy,
    ProviderFailure,
    RetryableProviderError,
    RetryPolicy,
)
from pkddz.engine import Seat
from pkddz.store import read_events


@pytest.fixture
async def instance(tmp_path):
    runtime = RuntimeHarness(tmp_path, extra_game=True)
    yield runtime
    await runtime.close()


async def pause(instance, elapsed):
    await instance.registry.suspend_manual("game")
    instance.clock.advance(elapsed)
    await instance.registry.resume_manual("game")


async def play(game):
    result = await game.sessions[Seat(0)].dispatch(
        "submit_action", {"turn_id": 1, "request_id": "clock-play", "cards": "3"}
    )
    assert result["ok"]


async def test_multiple_pauses_deduct_cumulative_time_and_keep_raw_deadline(instance):
    game = instance.registry.game("game")
    budget = game.tools.turn_budget()
    instance.clock.advance(1000)
    await pause(instance, 700)
    instance.clock.advance(200)
    await pause(instance, 400)
    instance.clock.advance(100)
    context = game.context(game.engine.state)
    assert context.game_clock_ms == 1300
    assert context.deadline_ms == instance.clock.value + 118700
    assert context.account is budget
    assert budget.snapshot().time_left_ms == 118700
    await play(game)
    facts = read_events(instance.registry.database.connection, "game")
    played = next(row for row in facts if row["type"] == "ActionPlayed")
    assert played["game_clock_ms"] == 1300
    assert game.engine.state.turn.payload.deadline_ms == instance.clock.value + 120000


async def test_one_game_pause_does_not_freeze_other_game_or_account(instance):
    first = instance.registry.game("game")
    second = instance.registry.game("other")
    first.tools.turn_budget()
    other_budget = second.tools.turn_budget()
    instance.clock.advance(1000)
    await pause(instance, 700)
    assert first.context(first.engine.state).game_clock_ms == 1000
    assert second.context(second.engine.state).game_clock_ms == 1700
    assert other_budget.snapshot().time_left_ms == 118300


def fail_cache(connection):
    connection.execute(
        "CREATE TRIGGER fail_clock_cache BEFORE UPDATE ON games "
        "BEGIN SELECT RAISE(ABORT, 'clock rollback'); END"
    )


async def test_rollback_resume_idempotence_and_account_reads_do_not_miscount(instance):
    game = instance.registry.game("game")
    account = game.tools.turn_budget()
    connection = instance.registry.database.connection
    instance.clock.advance(1000)
    fail_cache(connection)
    with pytest.raises(sqlite3.IntegrityError):
        await instance.registry.suspend_manual("game")
    connection.execute("DROP TRIGGER fail_clock_cache")
    instance.clock.advance(100)
    await instance.registry.suspend_manual("game")
    await instance.registry.suspend_manual("game")
    assert game.engine.context_account() is account
    instance.clock.advance(700)
    fail_cache(connection)
    with pytest.raises(sqlite3.IntegrityError):
        await instance.registry.resume_manual("game")
    connection.execute("DROP TRIGGER fail_clock_cache")
    instance.clock.advance(300)
    await instance.registry.resume_manual("game")
    await instance.registry.resume_manual("game")
    instance.clock.advance(100)
    assert game.context(game.engine.state).game_clock_ms == 1200
    assert account.snapshot().time_left_ms == 118800


async def test_rolled_back_next_turn_draft_does_not_hide_later_pause(instance):
    game = instance.registry.game("game")
    game.tools.turn_budget()
    connection = instance.registry.database.connection
    instance.clock.advance(1000)
    before = read_events(connection, "game")
    fail_cache(connection)
    with pytest.raises(sqlite3.IntegrityError):
        await play(game)
    assert read_events(connection, "game") == before
    connection.execute("DROP TRIGGER fail_clock_cache")
    await pause(instance, 700)
    instance.clock.advance(100)
    await play(game)
    facts = read_events(connection, "game")
    played = next(row for row in facts if row["type"] == "ActionPlayed")
    assert played["game_clock_ms"] == 1100


async def test_platform_retry_pause_uses_same_clock_projection_and_original_account(
    tmp_path,
):
    async def wait(milliseconds):
        assert milliseconds == 10
        runtime.clock.advance(700)

    runtime = ControlHarness(
        tmp_path, policy=DriverPolicy(RetryPolicy(2, 10, 20), wait)
    )
    failure = RetryableProviderError(ProviderFailure.RATE_LIMIT, "synthetic platform")
    provider = runtime.provider(script=[failure, response(submit())])
    provider.on_request = lambda _request: runtime.clock.advance(70)
    runtime.external.add(("game", Seat.FARMER_ONE))
    game = runtime.registry.game("game")
    account = game.turn_runtime().budget
    try:
        await runtime.controller.launch("game")
        facts = runtime.events()
        paused = next(row for row in facts if row["type"] == "TurnSuspended")
        resumed = next(row for row in facts if row["type"] == "TurnResumed")
        played = next(row for row in facts if row["type"] == "ActionPlayed")
        assert paused["game_clock_ms"] == resumed["game_clock_ms"] == 70
        assert played["game_clock_ms"] == 140
        assert account.snapshot().time_left_ms == 119930
    finally:
        await runtime.close()
