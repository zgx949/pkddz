"""tournament asyncio 调度：局间并发、供应商配额、费用准入和真实事件恢复。"""

import asyncio
import sqlite3
from collections import deque
from collections.abc import Awaitable, Callable
from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pkddz.agents import BotDriver
from pkddz.engine import GameStatus
from pkddz.store import open_database
from pkddz.tournament._bot import ConfiguredBot, bot_step
from pkddz.tournament._demo import prepare_demo
from pkddz.tournament._lease import checked_database_path, runner_lease
from pkddz.tournament._lifecycle import (
    ScheduledGame,
    create_scheduled,
    load_game,
    register_track,
    schedule,
)
from pkddz.tournament.config import AgentConfig, ConfigError, LoadedTrack, load_track

_TERMINAL = frozenset((GameStatus.FINISHED, GameStatus.FORFEITED))
type StopReason = Literal["cost_cap", "unknown_cost", "game_failed"]
type Step = Callable[[BotDriver, AgentConfig], Awaitable[None]]
type CostReader = Callable[[sqlite3.Connection, str], "CostSnapshot"]


@dataclass(frozen=True)
class CostSnapshot:
    """窄费用注入接口：known_usd 是累计已知美元，完整性必须显式为真。

    未知 usage 不能通过兼容的零标量绕过准入；算法与费率属于 T20。
    """

    known_usd: Decimal | None
    cost_complete: bool

    def stop_reason(self, cap: Decimal) -> StopReason | None:
        """先检查完整性/有限非负金额，再比较上限；异常数据 fail-closed。"""
        if self.cost_complete is not True or not isinstance(self.known_usd, Decimal):
            return "unknown_cost"
        if not self.known_usd.is_finite() or self.known_usd < 0:
            return "unknown_cost"
        if self.known_usd >= cap:
            return "cost_cap"
        return None


@dataclass(frozen=True)
class RunnerHooks:
    """只注入逐回合供应商边界和累计费用；不替换引擎、恢复或正式分。"""

    step: Step = bot_step
    cost: CostReader | None = None


@dataclass(frozen=True)
class RunResult:
    """本轮完成/跳过/遗留数；halt 是明确的费用或失败状态。"""

    completed: int
    skipped: int
    unfinished: int
    halt: StopReason | None


@dataclass(frozen=True)
class _Binding:
    connection: sqlite3.Connection
    track: LoadedTrack
    hooks: RunnerHooks
    limits: dict[str, asyncio.Semaphore]


class _Run:
    """单次运行的可变任务集合；所有操作在同一 asyncio 线程串行准入。"""

    def __init__(self, binding: _Binding) -> None:
        self.binding = binding
        self.queue = deque(schedule(binding.track))
        self.active: set[asyncio.Task[GameStatus]] = set()
        self.completed = 0
        self.skipped = 0
        self.halt: StopReason | None = None

    def fill(self) -> None:
        """仅在有并发空位时建局；费用检查与建局之间没有 await。"""
        maximum = self.binding.track.config.max_parallel_games
        while self.queue and len(self.active) < maximum:
            plan = self.queue.popleft()
            self._admit(plan)

    def _admit(self, plan: ScheduledGame) -> None:
        state = load_game(self.binding.connection, plan)
        if state is not None and state.status in _TERMINAL:
            self.skipped += 1
            return
        reason = _cost(self.binding).stop_reason(self.binding.track.config.cost_cap_usd)
        if reason is not None and self.halt != "game_failed":
            self.halt = reason
        if state is None and self.halt is not None:
            return
        if (
            state is not None
            and state.status == GameStatus.SUSPENDED
            and reason == "unknown_cost"
        ):
            return
        if state is None:
            state = create_scheduled(self.binding.connection, plan, self.binding.track)
        task = asyncio.create_task(
            _execute(self.binding, plan, state.events[-1].game_clock_ms)
        )
        self.active.add(task)

    def collect(self, done: set[asyncio.Task[GameStatus]]) -> None:
        """任务失败停止新建，仍等待已开局按 FR-TOUR-05 完成。"""
        self.active.difference_update(done)
        for task in done:
            self._collect_one(task)

    def _collect_one(self, task: asyncio.Task[GameStatus]) -> None:
        if task.exception() is not None:
            self.halt = "game_failed"
            return
        if task.result() in _TERMINAL:
            self.completed += 1
            return
        self.halt = "game_failed"

    def result(self) -> RunResult:
        total = len(schedule(self.binding.track))
        return RunResult(
            self.completed,
            self.skipped,
            total - self.completed - self.skipped,
            self.halt,
        )


async def run_track(
    connection: sqlite3.Connection,
    track: LoadedTrack,
    *,
    hooks: RunnerHooks = RunnerHooks(),
) -> RunResult:
    """运行严格加载的赛道；取消/错误保留已提交结果及未完成的真实前缀。

    费用达到上限不再创建游戏；已有 PLAYING/DEALT 局仍运行。单数据库运行租约
    拒绝重叠调度，避免两实例在同一局各持驱动；不跨 await 持有 SQLite 写事务。
    """
    _preflight(track, hooks)
    with runner_lease(connection):
        register_track(connection, track)
        run = _Run(_Binding(connection, track, hooks, _limits(track)))
        try:
            await _drain(run)
        finally:
            await _cancel_active(run.active)
        return run.result()


async def _drain(run: _Run) -> None:
    run.fill()
    while run.active:
        done, _pending = await asyncio.wait(
            run.active, return_when=asyncio.FIRST_COMPLETED
        )
        run.collect(done)
        run.fill()


async def _cancel_active(active: set[asyncio.Task[GameStatus]]) -> None:
    for task in active:
        task.cancel()
    await asyncio.gather(*active, return_exceptions=True)


def _preflight(track: LoadedTrack, hooks: RunnerHooks) -> None:
    if hooks.step is not bot_step:
        if hooks.cost is None:
            raise ConfigError("注入供应商边界时必须显式提供完整费用快照")
        return
    for agent in track.agents:
        if agent.provider != "bot" or agent.model_id not in ("random", "greedy"):
            raise ConfigError("当前入口只运行 random/greedy bot，供应商驱动尚未接入")


def _limits(track: LoadedTrack) -> dict[str, asyncio.Semaphore]:
    limits: dict[str, int] = {}
    for agent in track.agents:
        limits[agent.provider] = min(
            limits.get(agent.provider, agent.concurrency), agent.concurrency
        )
    return {provider: asyncio.Semaphore(limit) for provider, limit in limits.items()}


def _cost(binding: _Binding) -> CostSnapshot:
    if binding.hooks.cost is not None:
        return binding.hooks.cost(binding.connection, binding.track.config.id)
    # 零成本仅适用于没有任何付费调用日志的纯 bot 赛道，绝不累计兼容零标量。
    calls = binding.connection.execute(
        "SELECT 1 FROM llm_calls c JOIN games g ON c.game_id = g.id "
        "WHERE g.track_id = ? LIMIT 1",
        (binding.track.config.id,),
    ).fetchone()
    if calls is not None:
        return CostSnapshot(None, cost_complete=False)
    return CostSnapshot(Decimal(0), cost_complete=True)


async def _execute(
    binding: _Binding, plan: ScheduledGame, elapsed_ms: int
) -> GameStatus:
    driver = ConfiguredBot(
        binding.connection, plan.record.id, binding.track.config.budget, elapsed_ms
    )
    succeeded = False
    try:
        await _play(binding, driver)
        succeeded = driver.engine.state.status in _TERMINAL
        return driver.engine.state.status
    finally:
        if not succeeded and driver.engine.state.status == GameStatus.PLAYING:
            driver.suspend()


async def _play(binding: _Binding, driver: ConfiguredBot) -> None:
    await _step(binding, driver)
    while driver.engine.state.status == GameStatus.PLAYING:
        await _step(binding, driver)


async def _step(binding: _Binding, driver: ConfiguredBot) -> None:
    agents = {agent.id: agent for agent in binding.track.agents}
    seat = str(int(driver.engine.state.next_seat))
    agent = agents[driver.engine.state.created.payload.seat_map[seat]]
    capacity = binding.limits[agent.provider]
    # Gemini A1：仅 acquire 区间免时；取消时维持冻结，外层按真实状态持久化。
    driver.begin_capacity_wait()
    await capacity.acquire()
    try:
        driver.finish_capacity_wait()
        if driver.engine.state.status == GameStatus.DEALT:
            await driver.engine.start()
        if driver.engine.state.status == GameStatus.SUSPENDED:
            driver.resume()
        await binding.hooks.step(driver, agent)
    finally:
        capacity.release()
    # 此让出及 step 内的耗时均计费，不能被当成供应商排队退款。
    await asyncio.sleep(0)


async def run_file(path: Path, database: Path, root: Path) -> RunResult:
    """CLI 边界：仅随仓库的固定 Bot 演示准备输入，其他赛道必须完整提供引用。"""
    demo_path = Path(__file__).resolve().parents[3] / "configs/tracks/bot_demo.yaml"
    if path.resolve() == demo_path:
        prepare_demo(root)
    track = load_track(path, root=root)
    database = checked_database_path(database)
    database.parent.mkdir(parents=True, exist_ok=True)
    with closing(open_database(database)) as connection:
        return await run_track(connection, track)
