import asyncio
import json
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import replace
from decimal import Decimal

import pytest
from test_config import changed_track, demo_track

from pkddz.agents.bots import BotDriver
from pkddz.core import Side, official_scores
from pkddz.engine import GameStatus, Seat
from pkddz.store import list_games, open_database, read_events
from pkddz.tournament._bot import ConfiguredBot, bot_step
from pkddz.tournament._lifecycle import create_scheduled, load_game, schedule
from pkddz.tournament.config import BudgetConfig, ConfigError
from pkddz.tournament.runner import CostSnapshot, RunnerHooks, run_track


class Probe:
    """真实逐手执行外的异步供应商/费用边界；不用 SDK 或实际等待。"""

    def __init__(self, *, width=1, amount=Decimal(0), complete=True):
        """建立可控挂起点与独立计数。"""
        self.width = width
        self.amount = amount
        self.complete = complete
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.inflight = set()
        self.seen = set()
        self.peak = 0
        self.provider_active = Counter()
        self.provider_peak = Counter()
        self.concurrent_providers = 0
        self.fail_once = False
        self.stop_after_step = None

    def cost(self, connection, track_id):
        """提供包含完整性标志的合成累计费用。"""
        assert connection.in_transaction is False
        assert track_id == "bot_demo"
        return CostSnapshot(self.amount, cost_complete=self.complete)

    async def step(self, driver, agent):
        """在供应商配额内执行真实单步，证明没有同局重入。"""
        assert isinstance(driver, BotDriver)
        game_id = driver.engine.state.created.game_id
        assert game_id not in self.inflight
        assert (
            driver.engine.state.created.payload.seat_map[
                str(int(driver.engine.state.next_seat))
            ]
            == agent.id
        )
        self.inflight.add(game_id)
        self.seen.add(game_id)
        self.peak = max(self.peak, len(self.inflight))
        self.provider_active[agent.provider] += 1
        self.provider_peak[agent.provider] = max(
            self.provider_peak[agent.provider], self.provider_active[agent.provider]
        )
        self.concurrent_providers = max(
            self.concurrent_providers, len(+self.provider_active)
        )
        try:
            await self._step(driver)
        finally:
            self.inflight.remove(game_id)
            self.provider_active[agent.provider] -= 1

    async def _step(self, driver):
        await bot_step(
            driver, self._agent(driver).model_copy(update={"provider": "bot"})
        )
        if self.peak >= self.width:
            self.entered.set()
        await self.release.wait()
        if self.stop_after_step is not None:
            self.amount, self.complete = self.stop_after_step
        if self.fail_once:
            self.fail_once = False
            raise RuntimeError("sk-private-error")

    def _agent(self, driver):
        seat = str(int(driver.engine.state.next_seat))
        return self.agents[driver.engine.state.created.payload.seat_map[seat]]

    def hooks(self, track):
        """绑定本赛道选手，生产调度器仍负责全部身份/状态控制。"""
        self.agents = {agent.id: agent for agent in track.agents}
        return RunnerHooks(self.step, self.cost)


def checked_games(connection, expected):
    games = list_games(connection)
    assert len(games) == expected
    assert all(game.status == "FINISHED" for game in games)
    for game in games:
        checked_result(connection, game)
    return games


def checked_result(connection, game):
    events = read_events(connection, game.id)
    assert events[0]["type"] == "GameCreated"
    assert events[1]["type"] == "Dealt"
    assert [event["seq"] for event in events] == list(range(len(events)))
    assert sum(event["type"] == "GameCreated" for event in events) == 1
    assert events[-1]["type"] == "GameFinished"
    winner = Side(game.result["winner_side"])
    assert game.result["scores"] == list(official_scores(winner, Seat.LANDLORD))


async def test_two_deals_twelve_real_games_fairness_scores_and_restart(tmp_path):
    track = demo_track(tmp_path)
    with closing(open_database(tmp_path / "games.db")) as connection:
        result = await run_track(connection, track)
        assert (result.completed, result.skipped, result.unfinished, result.halt) == (
            12,
            0,
            0,
            None,
        )
        games = checked_games(connection, 12)
        for deal in track.dealset.deals:
            checked_rotation(games, deal.idx)
        before = connection.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        again = await run_track(connection, track)
        assert (again.completed, again.skipped) == (0, 12)
        assert connection.execute("SELECT COUNT(*) FROM events").fetchone()[0] == before


def checked_rotation(games, idx):
    group = [game for game in games if game.deal_id.endswith(f":{idx}")]
    assert len(group) == 6
    assert {game.perm_idx for game in group} == set(range(6))
    assert len({json.dumps(game.seat_map, sort_keys=True) for game in group}) == 6
    for seat in ("0", "1", "2"):
        checked_seat_counts(group, seat)


def checked_seat_counts(group, seat):
    assert set(Counter(game.seat_map[seat] for game in group).values()) == {2}


@pytest.mark.parametrize(("parallel", "provider_limit"), [(1, 3), (3, 3), (3, 1)])
async def test_real_async_parallelism_and_serial_game_turns(
    tmp_path, parallel, provider_limit
):
    track = changed_track(demo_track(tmp_path), max_parallel_games=parallel)
    track = replace(
        track,
        agents=tuple(
            agent.model_copy(update={"concurrency": provider_limit})
            for agent in track.agents
        ),
    )
    width = min(parallel, provider_limit)
    probe = Probe(width=width)
    with closing(open_database(tmp_path / "games.db")) as connection:
        task = asyncio.create_task(
            run_track(connection, track, hooks=probe.hooks(track))
        )
        await asyncio.wait_for(probe.entered.wait(), 5)
        assert len(list_games(connection)) == parallel
        probe.release.set()
        result = await task
        assert result.completed == 12
        assert probe.peak == width


@pytest.mark.parametrize("complete", [True, False])
async def test_cap_or_unknown_stops_new_games_but_finishes_opened(tmp_path, complete):
    track = demo_track(tmp_path)
    probe = Probe(width=3)
    probe.stop_after_step = (Decimal(1), complete)
    with closing(open_database(tmp_path / "games.db")) as connection:
        task = asyncio.create_task(
            run_track(connection, track, hooks=probe.hooks(track))
        )
        await asyncio.wait_for(probe.entered.wait(), 5)
        probe.release.set()
        result = await task
        assert result.completed == 3
        expected = "unknown_cost"
        if complete:
            expected = "cost_cap"
        assert result.halt == expected
        assert result.unfinished == 9
        checked_games(connection, 3)


@pytest.mark.parametrize(
    ("amount", "complete"),
    [
        (None, False),
        (Decimal(0), False),
        (Decimal("NaN"), True),
        (Decimal(-1), True),
        (Decimal(1), True),
    ],
)
async def test_fail_closed_before_first_game(tmp_path, amount, complete):
    track = demo_track(tmp_path)
    probe = Probe(amount=amount, complete=complete)
    with closing(open_database(tmp_path / "games.db")) as connection:
        result = await run_track(connection, track, hooks=probe.hooks(track))
        assert result.unfinished == 12
        assert result.halt is not None
        assert list_games(connection) == []


async def test_cancel_persists_pause_and_reopen_continues_real_prefix(tmp_path):
    track = demo_track(tmp_path)
    path = tmp_path / "games.db"
    probe = Probe(width=3)
    with closing(open_database(path)) as connection:
        task = asyncio.create_task(
            run_track(connection, track, hooks=probe.hooks(track))
        )
        await asyncio.wait_for(probe.entered.wait(), 5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        games = list_games(connection)
        assert len(games) == 3
        assert {game.status for game in games} == {"SUSPENDED"}
        prefixes = {game.id: read_events(connection, game.id) for game in games}
        assert all(has_action(prefix) for prefix in prefixes.values())
    with closing(open_database(path)) as connection:
        result = await run_track(connection, track)
        assert result.completed == 12
        checked_games(connection, 12)
        for game_id, prefix in prefixes.items():
            assert read_events(connection, game_id)[: len(prefix)] == prefix


def has_action(prefix):
    return any(event["type"] == "ActionPlayed" for event in prefix)


async def test_supplier_independent_limits(tmp_path):
    track = demo_track(tmp_path)
    providers = ("openai", "anthropic", "gemini")
    agents = tuple(
        replace_provider(agent, provider)
        for agent, provider in zip(track.agents, providers, strict=True)
    )
    track = replace(track, agents=agents)
    probe = Probe(width=2)
    with closing(open_database(tmp_path / "games.db")) as connection:
        task = asyncio.create_task(
            run_track(connection, track, hooks=probe.hooks(track))
        )
        await asyncio.wait_for(probe.entered.wait(), 5)
        probe.release.set()
        assert (await task).completed == 12
        assert probe.concurrent_providers >= 2
        assert dict(probe.provider_peak) == dict.fromkeys(providers, 1)


def replace_provider(agent, provider):
    return agent.model_copy(update={"provider": provider, "concurrency": 1})


async def test_config_budget_applies_to_every_turn(tmp_path):
    track = demo_track(tmp_path)
    budget = BudgetConfig(turn_time_ms=9000, queries=3, submits=1)
    track = replace(track, config=track.config.model_copy(update={"budget": budget}))
    with closing(open_database(tmp_path / "games.db")) as connection:
        assert (await run_track(connection, track)).completed == 12
        turns = connection.execute(
            "SELECT payload_json FROM events WHERE type = 'TurnStarted'"
        ).fetchall()
        assert len(turns) > 12
        assert all(
            json.loads(row[0])["budget"] == budget.snapshot().model_dump()
            for row in turns
        )


async def test_step_exception_retains_other_results_and_is_recoverable(tmp_path):
    track = demo_track(tmp_path)
    probe = Probe()
    probe.release.set()
    probe.fail_once = True
    with closing(open_database(tmp_path / "games.db")) as connection:
        failed = await run_track(connection, track, hooks=probe.hooks(track))
        assert failed.halt == "game_failed"
        assert failed.completed == 2
        assert Counter(game.status for game in list_games(connection)) == {
            "FINISHED": 2,
            "SUSPENDED": 1,
        }
        recovered = await run_track(connection, track)
        assert (recovered.completed, recovered.skipped) == (10, 2)
        checked_games(connection, 12)


async def test_atomic_creation_failure_leaves_no_empty_game(tmp_path):
    track = demo_track(tmp_path)
    with closing(open_database(tmp_path / "games.db")) as connection:
        connection.execute(
            "CREATE TRIGGER fail_deal BEFORE INSERT ON events "
            "WHEN NEW.type = 'Dealt' BEGIN "
            "SELECT RAISE(ABORT, 'test failure'); END"
        )
        with pytest.raises(sqlite3.IntegrityError):
            await run_track(connection, track)
        assert list_games(connection) == []
        assert connection.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0


async def test_no_duplicate_runner_or_mismatched_track(tmp_path):
    track = demo_track(tmp_path)
    probe = Probe(width=3)
    path = tmp_path / "games.db"
    with closing(open_database(path)) as connection:
        task = asyncio.create_task(
            run_track(connection, track, hooks=probe.hooks(track))
        )
        await asyncio.wait_for(probe.entered.wait(), 5)
        with pytest.raises(ConfigError, match="已有赛事"):
            await run_track(connection, track)
        probe.release.set()
        await task
        changed = changed_track(track, name="different")
        with pytest.raises(ConfigError, match="不同配置"):
            await run_track(connection, changed)


async def test_recovery_reads_events_not_terminal_cache(tmp_path):
    track = demo_track(tmp_path)
    with closing(open_database(tmp_path / "games.db")) as connection:
        await run_track(connection, track)
        plan = schedule(track)[0]
        connection.execute(
            "UPDATE games SET status='PLAYING' WHERE id=?", (plan.record.id,)
        )
        connection.commit()
        assert load_game(connection, plan).status == GameStatus.FINISHED
        assert (await run_track(connection, track)).skipped == 12
        checked_games(connection, 12)


@pytest.mark.parametrize("complete", [True, False])
async def test_suspended_resume_cap_continues_unknown_blocks(tmp_path, complete):
    track = demo_track(tmp_path)
    probe = Probe(amount=Decimal(1), complete=complete)
    probe.release.set()
    with closing(open_database(tmp_path / "games.db")) as connection:
        plan = schedule(track)[0]
        create_scheduled(connection, plan, track)
        driver = ConfiguredBot(connection, plan.record.id, track.config.budget, 0)
        await driver.engine.start()
        await bot_step(driver, track.agents[0])
        driver.suspend()
        prefix = read_events(connection, plan.record.id)
        result = await run_track(connection, track, hooks=probe.hooks(track))
        if complete:
            assert result.completed == 1
            checked_games(connection, 1)
            return
        assert result.completed == 0
        assert result.halt == "unknown_cost"
        assert read_events(connection, plan.record.id) == prefix


async def test_compatibility_zero_call_does_not_establish_known_zero(tmp_path):
    track = demo_track(tmp_path)
    with closing(open_database(tmp_path / "games.db")) as connection:
        plan = schedule(track)[0]
        create_scheduled(connection, plan, track)
        connection.execute(
            "INSERT INTO llm_calls (game_id,turn_id,seat,agent_id,request_json,"
            "input_tokens,output_tokens,cost_usd,latency_ms,ts) "
            "VALUES (?,0,0,?,'{}',0,0,0,0,'2026-11-28T00:00:00Z')",
            (plan.record.id, track.agents[0].id),
        )
        connection.commit()
        result = await run_track(connection, track)
        assert (result.completed, result.unfinished, result.halt) == (
            1,
            11,
            "unknown_cost",
        )
        checked_games(connection, 1)
