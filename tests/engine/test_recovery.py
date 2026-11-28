import sqlite3
from contextlib import closing
from functools import partial

import pytest
from test_random_games import (
    Choices,
    Clock,
    checked_step,
    database,
    finish,
    started,
)

from pkddz.agents.bots import BotDriver, Decision
from pkddz.core import RulesConfig
from pkddz.engine import GameStatus, Seat
from pkddz.store import open_database, read_events


async def run_baseline(path, rules):
    with closing(database(path, rules=rules)) as connection:
        clock = Clock()
        driver = await started(connection, clock)
        await finish(driver, partial(timed_policy, Choices()))
        return driver.engine.state, read_events(connection, "game")


def timed_policy(choices, moves):
    decision = choices.policy(moves)
    return Decision(decision.text, choices.position % 5)


@pytest.mark.parametrize("cut", [1, 7, 23])
@pytest.mark.parametrize(
    "rules", [RulesConfig(), RulesConfig(allow_four_with_two=False)]
)
async def test_disk_recovery_matches_uninterrupted_state_events_scores(
    tmp_path, cut, rules
):
    expected, expected_events = await run_baseline(tmp_path / "baseline.db", rules)
    path = tmp_path / "interrupted.db"
    with closing(database(path, rules=rules)) as connection:
        clock = Clock()
        driver = await started(connection, clock)
        choices = Choices()
        for _ in range(cut):
            await checked_step(driver, partial(timed_policy, choices))
        state = driver.engine.state
        last = state.history[-1]
        replay = (
            Seat(last.payload.seat),
            last.payload.turn_id,
            last.payload.request_id,
            last.payload.move.text,
        )
        del driver, choices, state, clock, last
    with closing(open_database(path)) as connection:
        raw = read_events(connection, "game")
        # 仅从磁盘可信事实恢复时间；没有保留引擎、预算或driver内存。
        clock = Clock(raw[-1]["game_clock_ms"])
        driver = BotDriver(connection, "game", clock.binding())
        before = read_events(connection, "game")
        result = await driver.engine.submit(*replay)
        assert result.duplicate
        assert read_events(connection, "game") == before
        choices = Choices(len(driver.engine.state.history))
        await finish(driver, partial(timed_policy, choices))
        assert driver.engine.state == expected
        assert read_events(connection, "game") == expected_events
        assert driver.engine.state.result == expected.result


async def test_recovery_after_rejected_request_keeps_idempotency_and_budget(tmp_path):
    path = tmp_path / "illegal.db"
    with closing(database(path)) as connection:
        driver = await started(connection, Clock())
        first = await driver.submit(Decision("INVALID", 19), "invalid")
        del driver
    with closing(open_database(path)) as connection:
        raw = read_events(connection, "game")
        driver = BotDriver(
            connection, "game", Clock(raw[-1]["game_clock_ms"]).binding()
        )
        budget = driver.budget.snapshot()
        assert budget.submits_left == 1
        assert budget.time_left_ms == 119981
        replay = await driver.submit(Decision("3"), "invalid")
        assert replay.duplicate
        assert replay.response == first.response
        assert read_events(connection, "game") == raw
        assert driver.budget.snapshot() == budget
        await driver.submit(Decision("INVALID"), "invalid2")
        assert driver.engine.state.status == GameStatus.FORFEITED


async def test_recovery_of_suspended_game_never_forfeits_player(tmp_path):
    path = tmp_path / "paused.db"
    with closing(database(path)) as connection:
        driver = await started(connection, Clock())
        driver.suspend()
        del driver
    with closing(open_database(path)) as connection:
        clock = Clock()
        driver = BotDriver(connection, "game", clock.binding())
        clock.wait(900000)
        assert driver.engine.state.status == GameStatus.SUSPENDED
        assert driver.engine.state.result is None
        assert driver.budget.snapshot().time_left_ms == 120000
        driver.resume()
        await finish(driver, Choices().policy)


async def failed_insert(connection, driver):
    connection.execute(
        "CREATE TEMP TRIGGER fail_event BEFORE INSERT ON events "
        "BEGIN SELECT RAISE(ABORT, 'recovery SQL failure'); END"
    )
    with pytest.raises(sqlite3.IntegrityError, match="recovery SQL failure"):
        await driver.submit(Decision("INVALID", 17), "platform")
    connection.execute("DROP TRIGGER fail_event")


async def sql_trajectory(path, *, interrupted):
    connection = database(path)
    clock = Clock()
    driver = await started(connection, clock)
    if interrupted:
        await failed_insert(connection, driver)
    await driver.submit(Decision("INVALID", 9), "platform")
    clock.wait(23)
    driver.suspend()
    clock.wait(999999)
    if interrupted:
        connection.close()
        del driver, clock
        connection = open_database(path)
        raw = read_events(connection, "game")
        clock = Clock(raw[-1]["game_clock_ms"])
        driver = BotDriver(connection, "game", clock.binding())
    driver.resume()
    assert driver.budget.snapshot().time_left_ms == 119968
    assert driver.budget.snapshot().submits_left == 1
    replay = await driver.submit(Decision("different", 120000), "platform")
    assert replay.duplicate
    await finish(driver, partial(timed_policy, Choices()))
    result = driver.engine.state, read_events(connection, "game")
    connection.close()
    return result


async def test_failed_sql_then_pause_recovery_matches_uninterrupted_trajectory(
    tmp_path,
):
    expected = await sql_trajectory(tmp_path / "baseline-sql.db", interrupted=False)
    actual = await sql_trajectory(tmp_path / "recovered-sql.db", interrupted=True)
    assert actual == expected
