"""独立预审反例及截止/持久化有限失败边界，全部经过真实SQLite和引擎。"""

import sqlite3
from contextlib import closing

import pytest
from support import Clock, database, started

from pkddz.agents.bots import BotDriver, Decision, greedy_bot
from pkddz.engine import CallKind, CallStatus, GameStatus, Seat
from pkddz.store import open_database, read_action_request, read_events

FAIL_INSERT = (
    "CREATE TEMP TRIGGER fail_event BEFORE INSERT ON events "
    "BEGIN SELECT RAISE(ABORT, 'SQL failure'); END"
)


async def advance_to(driver, seat):
    while driver.engine.state.next_seat != seat:
        assert (await driver.step(greedy_bot)).response["ok"]


@pytest.mark.parametrize("seat", list(Seat))
@pytest.mark.parametrize("elapsed", [119999, 120000, 120001])
async def test_preexpired_turn_reaches_engine_timeout(tmp_path, seat, elapsed):
    with closing(database(tmp_path / "expired.db")) as connection:
        clock = Clock()
        driver = await started(connection, clock)
        await advance_to(driver, seat)
        clock.wait(elapsed)
        result = await driver.step(greedy_bot)
        if elapsed < 120000:
            assert result.response["ok"]
            return
        assert result.response["reason_code"] == "BUDGET_EXHAUSTED"
        assert driver.engine.state.status == GameStatus.FORFEITED
        payload = driver.engine.state.result.payload
        assert payload.cause == "timeout"
        assert payload.fault_seat == seat
        assert sum(payload.scores) == 0
        assert len(driver.engine.state.history) == int(seat)


async def test_policy_computation_can_cross_deadline(tmp_path):
    with closing(database(tmp_path / "policy.db")) as connection:
        clock = Clock()
        driver = await started(connection, clock)

        def slow_policy(moves):
            clock.wait(120000)
            return greedy_bot(moves)

        result = await driver.step(slow_policy)
        assert result.response["reason_code"] == "BUDGET_EXHAUSTED"
        assert driver.engine.state.result.payload.cause == "timeout"


@pytest.mark.parametrize("seat", list(Seat))
@pytest.mark.parametrize("elapsed", [119999, 120000, 120001])
async def test_reopened_budget_at_deadline(tmp_path, seat, elapsed):
    path = tmp_path / "reopen.db"
    with closing(database(path)) as connection:
        driver = await started(connection, Clock())
        await advance_to(driver, seat)
        del driver
    with closing(open_database(path)) as connection:
        driver = BotDriver(connection, "game", Clock(elapsed).binding())
        result = await driver.step(greedy_bot)
        if elapsed < 120000:
            assert result.response["ok"]
            return
        assert driver.engine.state.result.payload.cause == "timeout"
        assert driver.engine.state.result.payload.fault_seat == seat
        assert sum(driver.engine.state.result.payload.scores) == 0


@pytest.mark.parametrize("legal", [False, True])
async def test_failed_sql_refunds_only_unpersisted_attempt(tmp_path, legal):
    with closing(database(tmp_path / "sql.db")) as connection:
        clock = Clock()
        driver = await started(connection, clock)
        driver.moves()
        before = read_events(connection, "game")
        account = driver.budget
        budget = account.snapshot()
        text = "INVALID"
        if legal:
            text = greedy_bot(driver.moves()).text
        connection.execute(FAIL_INSERT)
        with pytest.raises(sqlite3.IntegrityError, match="SQL failure"):
            await driver.submit(Decision(text, 17), "failed-sql")
        assert read_events(connection, "game") == before
        assert read_action_request(connection, "game", "failed-sql") is None
        assert driver.budget.snapshot() == budget
        connection.execute("DROP TRIGGER fail_event")
        result = await driver.submit(greedy_bot(driver.moves()), "failed-sql")
        assert result.response["ok"]
        assert (
            account.reserve(
                "bot-attempt-1", CallKind.SUBMIT, request_id="failed-sql"
            ).status
            == CallStatus.ROLLED_BACK
        )
        assert driver.engine.state.history[0].game_clock_ms == 0


async def test_pause_at_deadline_does_not_charge_platform_wait(tmp_path):
    with closing(database(tmp_path / "pause-near-deadline.db")) as connection:
        clock = Clock()
        driver = await started(connection, clock)
        clock.wait(119999)
        driver.suspend()
        clock.wait(900000)
        driver.resume()
        assert driver.budget.snapshot().time_left_ms == 1
        assert (await driver.step(greedy_bot)).response["ok"]


async def test_io_failure_from_trusted_wait_is_loud_and_recoverable(tmp_path):
    with closing(database(tmp_path / "io.db")) as connection:
        clock = Clock()
        driver = await started(connection, clock)

        def failed_wait(milliseconds):
            clock.wait(milliseconds)
            raise OSError("trusted wait failed")

        driver_clock = type(clock.binding())(clock.now, clock.utc, failed_wait)
        driver = BotDriver(connection, "game", driver_clock)
        with pytest.raises(OSError, match="trusted wait failed"):
            await driver.submit(Decision("INVALID", 17), "io")
        assert driver.budget.snapshot().time_left_ms == 120000
        assert driver.budget.snapshot().submits_left == 2


def lose_delivery(driver, monkeypatch):
    original = driver.engine.submit

    async def lost_delivery(*args, **kwargs):
        await original(*args, **kwargs)
        raise OSError("delivery failed after commit")

    # 仅在真实引擎已完成提交之后注入传递异常；事务/规则未替换。
    monkeypatch.setattr(driver.engine, "submit", lost_delivery)


@pytest.mark.parametrize("accepted", [False, True])
async def test_persisted_failure_is_not_refunded_or_reexecuted(
    tmp_path, monkeypatch, accepted
):
    with closing(database(tmp_path / "committed.db")) as connection:
        clock = Clock()
        driver = await started(connection, clock)
        text = "INVALID"
        if accepted:
            text = greedy_bot(driver.moves()).text
        lose_delivery(driver, monkeypatch)
        with pytest.raises(OSError, match="after commit"):
            await driver.submit(Decision(text, 17), "committed")
        before = read_events(connection, "game")
        assert read_action_request(connection, "game", "committed") is not None
        if accepted:
            assert driver.budget.snapshot().time_left_ms == 120000
            assert driver.budget.snapshot().submits_left == 2
        else:
            assert driver.budget.snapshot().time_left_ms == 119983
            assert driver.budget.snapshot().submits_left == 1
        replay = await driver.engine.submit(Seat.LANDLORD, 1, "committed", "different")
        assert replay.duplicate
        assert read_events(connection, "game") == before
        assert (await driver.step(greedy_bot)).response["ok"]
