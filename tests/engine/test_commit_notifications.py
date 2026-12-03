"""B1 所有真实写者、SQL回滚、顺序、取消及外层工具锁。"""

import asyncio
import sqlite3
from contextlib import closing

import pytest
from event_fixtures import initial_events
from game_fixtures import context, database
from tests.agents.tooling.tool_support import Accounts, Clock

from pkddz.agents import PlayerTools
from pkddz.engine import GameBoundaryError, GameEngine, Seat, ToolCall
from pkddz.store import read_events


async def cancel_drain(engine):
    entered = asyncio.Event()

    async def drain():
        entered.set()
        await engine.drain_notifications()

    draining = asyncio.create_task(drain())
    await entered.wait()
    draining.cancel()
    with pytest.raises(asyncio.CancelledError):
        await draining


async def test_all_writers_are_queued_once_after_real_commit(tmp_path):
    observed = []

    async def notified(state, events):
        stored = read_events(connection, "game")
        assert stored[events[-1].seq] == events[-1].model_dump(mode="json")
        assert state.events[-1] == events[-1]
        observed.append(tuple(item.seq for item in events))

    with closing(database(tmp_path / "game.db", initial_events()[:2])) as connection:
        engine = GameEngine(connection, "game", context, after_commit=notified)
        await engine.start()
        await engine.start()
        await engine.tool_called(
            ToolCall(Seat.FARMER_ONE, "get_rules", {}, ok=True, ms=0)
        )
        await engine.record_input_failure(
            ToolCall(
                Seat.LANDLORD, "submit_action", {"request_id": "bad"}, ok=False, ms=0
            )
        )
        first = await engine.submit(Seat.LANDLORD, 1, "r", "?")
        repeated = await engine.submit(Seat.LANDLORD, 999, "r", "3")
        assert repeated.duplicate and repeated.response == first.response
        await engine.suspend(1, "manual", "hold")
        await engine.suspend(1, "manual", "hold")
        await engine.resume(1)
        await engine.resume(1)
        await engine.fault(1, Seat.LANDLORD, "tool_budget")
        await engine.drain_notifications()
        assert observed == [(2,), (3,), (4,), (5, 6), (7,), (8,), (9,)]


async def test_sql_rollback_never_notifies_or_advances_cache(tmp_path):
    observed = []

    async def notified(state, events):
        observed.append((state, events))

    with closing(database(tmp_path / "game.db")) as connection:
        engine = GameEngine(connection, "game", context, after_commit=notified)
        before = engine.state
        connection.execute(
            "CREATE TRIGGER reject_cache BEFORE UPDATE ON games "
            "BEGIN SELECT RAISE(ABORT, 'deterministic rollback'); END"
        )
        with pytest.raises(sqlite3.IntegrityError):
            await engine.suspend(1, "manual", "hold")
        await engine.drain_notifications()
        assert not observed
        assert engine.state is before
        assert len(read_events(connection, "game")) == 3


async def test_uncommitted_outer_transaction_is_rejected(tmp_path):
    with closing(database(tmp_path / "game.db")) as connection:
        engine = GameEngine(connection, "game", context)
        connection.execute("BEGIN")
        with pytest.raises(GameBoundaryError, match="外部事务"):
            await engine.suspend(1, "manual", "hold")
        connection.rollback()
        assert len(read_events(connection, "game")) == 3


async def test_commit_first_await_cancellation_keeps_notification(tmp_path):
    delivered = asyncio.Event()

    async def notified(state, events):
        assert state.events[-1] == events[-1]
        delivered.set()

    with closing(database(tmp_path / "game.db")) as connection:
        engine = GameEngine(connection, "game", context, after_commit=notified)

        async def caller():
            await engine.suspend(1, "manual", "hold")
            # 写入口同步完成直到返回；首个真实挂起点取消自己。
            asyncio.current_task().cancel()
            await asyncio.Event().wait()

        task = asyncio.create_task(caller())
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.wait_for(delivered.wait(), 1)
        await engine.drain_notifications()
        assert read_events(connection, "game")[-1]["type"] == "TurnSuspended"


async def test_serial_queue_failure_then_next_and_cancelled_drain(tmp_path, caplog):
    entered = asyncio.Event()
    release = asyncio.Event()
    order = []

    async def notified(state, events):
        seq = events[0].seq
        order.append(("enter", seq))
        if seq == 3:
            entered.set()
            await release.wait()
            raise RuntimeError("sk-secret-not-logged")
        assert state.events[-1].seq == seq
        order.append(("done", seq))

    with closing(database(tmp_path / "game.db")) as connection:
        engine = GameEngine(connection, "game", context, after_commit=notified)
        await engine.suspend(1, "manual", "hold")
        await engine.resume(1)
        await engine.suspend(1, "manual", "hold")
        await asyncio.wait_for(entered.wait(), 1)
        await cancel_drain(engine)
        release.set()
        await engine.drain_notifications()
        assert order == [
            ("enter", 3),
            ("enter", 4),
            ("done", 4),
            ("enter", 5),
            ("done", 5),
        ]
        assert "notification failed" in caplog.text
        assert "sk-secret" not in caplog.text
        assert len(read_events(connection, "game")) == 6


async def test_callback_can_acquire_outer_tools_lock_without_deadlock(tmp_path):
    accounts = Accounts(Clock())
    lock_entered = asyncio.Event()

    async def notified(state, events):
        del state, events
        async with tools.acquire_lock():
            lock_entered.set()

    with closing(database(tmp_path / "game.db")) as connection:
        engine = GameEngine(connection, "game", accounts.context, after_commit=notified)
        tools = PlayerTools(connection, engine, accounts.budget_for)

        async def operation():
            async with tools.acquire_lock():
                await tools.session(Seat.LANDLORD).dispatch("get_rules", {})
            await engine.drain_notifications()

        await asyncio.wait_for(operation(), 1)
        assert lock_entered.is_set()


async def test_synchronous_callback_failure_does_not_stop_next_commit(tmp_path, caplog):
    calls = []

    async def delivered():
        return None

    def notified(state, events):
        del state
        calls.append(events[0].seq)
        if events[0].seq == 3:
            raise ValueError("sk-secret-never-log")
        return delivered()

    with closing(database(tmp_path / "game.db")) as connection:
        engine = GameEngine(connection, "game", context, after_commit=notified)
        await engine.suspend(1, "manual", "hold")
        await engine.resume(1)
        await engine.drain_notifications()
        assert calls == [3, 4]
        assert len(read_events(connection, "game")) == 5
        assert "notification failed" in caplog.text
        assert "sk-secret" not in caplog.text
