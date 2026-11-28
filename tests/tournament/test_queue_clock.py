"""Gemini A1：只排除获取供应商容量的等待，真实预算与恢复事件精确一致。"""

import asyncio
from contextlib import closing
from dataclasses import replace
from decimal import Decimal

import pytest
from test_config import changed_track, demo_track

from pkddz.store import open_database, read_events
from pkddz.tournament import _bot
from pkddz.tournament._bot import ConfiguredBot, bot_step
from pkddz.tournament._lifecycle import create_scheduled, load_game, schedule
from pkddz.tournament.config import BudgetConfig
from pkddz.tournament.runner import CostSnapshot, RunnerHooks, run_track


def queued_track(root, maximum=3):
    track = changed_track(demo_track(root), max_parallel_games=maximum)
    budget = BudgetConfig(turn_time_ms=1000, queries=16, submits=2)
    agents = tuple(
        agent.model_copy(update={"concurrency": 1}) for agent in track.agents
    )
    return replace(
        track, agents=agents, config=track.config.model_copy(update={"budget": budget})
    )


def cap_after(count):
    def cost(connection, _track_id):
        current = connection.execute("SELECT COUNT(*) FROM games").fetchone()[0]
        if current >= count:
            return CostSnapshot(Decimal(1), cost_complete=True)
        return CostSnapshot(Decimal(0), cost_complete=True)

    return cost


async def test_original_three_games_queue_excluded_actual_step_delay_charged(
    tmp_path, monkeypatch
):
    track = queued_track(tmp_path)
    fake_ns = [0]
    monkeypatch.setattr(_bot.time, "monotonic_ns", lambda: fake_ns[0])
    entered, release = asyncio.Event(), asyncio.Event()
    samples = {}

    async def step(driver, agent):
        game_id = driver.engine.state.created.game_id
        if game_id not in samples:
            samples[game_id] = driver.budget.snapshot().time_left_ms
        if not entered.is_set():
            entered.set()
            await release.wait()
        await bot_step(driver, agent)

    with closing(open_database(tmp_path / "queue.db")) as connection:
        task = asyncio.create_task(
            run_track(connection, track, hooks=RunnerHooks(step, cap_after(3)))
        )
        await asyncio.wait_for(entered.wait(), 5)
        await asyncio.sleep(0)
        fake_ns[0] = 1001 * 1_000_000
        release.set()
        assert (await task).completed == 3
        assert list(samples.values()) == [1000, 1000, 1000]
        rows = connection.execute("SELECT status, result_json FROM games").fetchall()
        assert sorted(row[0] for row in rows) == ["FINISHED", "FINISHED", "FORFEITED"]
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM events WHERE type='TurnSuspended'"
            ).fetchone()[0]
            == 0
        )
        first = next(iter(samples))
        assert read_events(connection, first)[-1]["payload"]["cause"] == "timeout"


class SecondTurnQueue:
    """首局开放第二回合后，让第二局占用供应商容量。"""

    def __init__(self):
        """建立精确门闩，不使用真实延迟。"""
        self.first = None
        self.drivers = {}
        self.samples = []
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def step(self, driver, agent):
        """记录真实回合余额，仅第二局的实际 step 被门闩阻塞。"""
        game_id = driver.engine.state.created.game_id
        self.drivers[game_id] = driver
        if self.first is None:
            self.first = game_id
        self.samples.append(
            (
                game_id,
                driver.engine.state.turn.payload.turn_id,
                driver.budget.snapshot().time_left_ms,
                driver.context(driver.engine.state).game_clock_ms,
            )
        )
        if game_id != self.first and not self.entered.is_set():
            self.entered.set()
            await self.release.wait()
        await bot_step(driver, agent)


async def open_second_turn_queue(connection, track, probe):
    task = asyncio.create_task(
        run_track(connection, track, hooks=RunnerHooks(probe.step, cap_after(2)))
    )
    await asyncio.wait_for(probe.entered.wait(), 5)
    await asyncio.sleep(0)
    driver = probe.drivers[probe.first]
    assert driver.engine.state.turn.payload.turn_id == 2
    return task, driver


async def test_open_second_turn_wait_does_not_consume_time(tmp_path, monkeypatch):
    track = queued_track(tmp_path, maximum=2)
    fake_ns = [0]
    monkeypatch.setattr(_bot.time, "monotonic_ns", lambda: fake_ns[0])
    probe = SecondTurnQueue()
    with closing(open_database(tmp_path / "second.db")) as connection:
        task, driver = await open_second_turn_queue(connection, track, probe)
        fake_ns[0] = 1001 * 1_000_000
        assert driver.context(driver.engine.state).game_clock_ms == 0
        assert driver.budget.snapshot().time_left_ms == 1000
        probe.release.set()
        assert (await task).completed == 2
        second = [row for row in probe.samples if row[:2] == (probe.first, 2)]
        assert second == [(probe.first, 2, 1000, 0)]
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM events WHERE type='TurnSuspended'"
            ).fetchone()[0]
            == 0
        )


async def test_open_turn_queue_cancel_reopen_exact_clock_and_budget(
    tmp_path, monkeypatch
):
    track = queued_track(tmp_path, maximum=2)
    fake_ns = [0]
    monkeypatch.setattr(_bot.time, "monotonic_ns", lambda: fake_ns[0])
    probe = SecondTurnQueue()
    path = tmp_path / "cancel.db"
    with closing(open_database(path)) as connection:
        task, driver = await open_second_turn_queue(connection, track, probe)
        fake_ns[0] = 1001 * 1_000_000
        assert driver.context(driver.engine.state).game_clock_ms == 0
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        prefix = read_events(connection, probe.first)
        assert prefix[-1]["type"] == "TurnSuspended"
        assert (
            prefix[-1]["game_clock_ms"] == driver.engine.state.turn.game_clock_ms == 0
        )
        assert driver.budget.snapshot().time_left_ms == 1000
    recovered = []

    async def step(driver, agent):
        if driver.engine.state.created.game_id == probe.first and not recovered:
            recovered.append(
                (
                    driver.budget.snapshot().time_left_ms,
                    driver.context(driver.engine.state).game_clock_ms,
                )
            )
        await bot_step(driver, agent)

    with closing(open_database(path)) as connection:
        result = await run_track(
            connection, track, hooks=RunnerHooks(step, cap_after(2))
        )
        assert result.completed == 2
        assert recovered == [(1000, 0)]
        assert read_events(connection, probe.first)[: len(prefix)] == prefix
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


@pytest.mark.parametrize("initial", ["DEALT", "SUSPENDED"])
async def test_cancel_before_initial_capacity_keeps_original_prefix(
    tmp_path, monkeypatch, initial
):
    track = queued_track(tmp_path, maximum=2)
    monkeypatch.setattr(_bot.time, "monotonic_ns", lambda: 0)
    entered, hold = asyncio.Event(), asyncio.Event()

    async def step(driver, agent):
        await bot_step(driver, agent)
        entered.set()
        await hold.wait()

    with closing(open_database(tmp_path / "initial.db")) as connection:
        plans = schedule(track)
        create_scheduled(connection, plans[0], track)
        create_scheduled(connection, plans[1], track)
        if initial == "SUSPENDED":
            driver = ConfiguredBot(
                connection, plans[1].record.id, track.config.budget, 0
            )
            await driver.engine.start()
            driver.suspend()
        prefix = read_events(connection, plans[1].record.id)
        task = asyncio.create_task(
            run_track(connection, track, hooks=RunnerHooks(step, cap_after(2)))
        )
        await asyncio.wait_for(entered.wait(), 5)
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert read_events(connection, plans[1].record.id) == prefix
        assert load_game(connection, plans[1]).status.value == initial


async def test_loop_yield_time_is_charged(tmp_path, monkeypatch):
    track = queued_track(tmp_path, maximum=1)
    fake_ns = [0]
    monkeypatch.setattr(_bot.time, "monotonic_ns", lambda: fake_ns[0])
    samples = []

    def advance():
        fake_ns[0] += 7 * 1_000_000

    async def step(driver, agent):
        turn_id = driver.engine.state.turn.payload.turn_id
        if turn_id == 2:
            samples.append(driver.budget.snapshot().time_left_ms)
        await bot_step(driver, agent)
        if turn_id == 1:
            # 回调在 runner 的 sleep(0) 期间执行，位于下次 acquire 免时区间之外。
            asyncio.get_running_loop().call_soon(advance)

    with closing(open_database(tmp_path / "yield.db")) as connection:
        result = await run_track(
            connection, track, hooks=RunnerHooks(step, cap_after(1))
        )
        assert result.completed == 1
        assert samples == [993]
