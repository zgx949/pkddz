"""tournament 的 T12 适配边界：配置预算、可恢复时钟和隔离策略。"""

import sqlite3
import time
from dataclasses import replace
from datetime import UTC, datetime

from pkddz.agents import BotClock, BotDriver, Decision, greedy_bot, random_bot
from pkddz.core import Move
from pkddz.engine import ExecutionContext, GameState, GameStatus, TurnBudget
from pkddz.tournament.config import AgentConfig, BudgetConfig, ConfigError


class _Clock:
    def __init__(self, elapsed_ms: int) -> None:
        self._origin = time.monotonic_ns()
        self._elapsed = elapsed_ms
        self._excluded_ns = 0
        self._waiting_ns: int | None = None

    def now(self) -> int:
        sampled_ns = self._waiting_ns
        if sampled_ns is None:
            sampled_ns = time.monotonic_ns()
        elapsed_ns = sampled_ns - self._origin - self._excluded_ns
        return self._elapsed + elapsed_ns // 1_000_000

    def wait(self, milliseconds: int) -> None:
        self._elapsed += milliseconds

    def begin_capacity_wait(self) -> None:
        if self._waiting_ns is None:
            self._waiting_ns = time.monotonic_ns()

    def finish_capacity_wait(self) -> None:
        if self._waiting_ns is not None:
            self._excluded_ns += time.monotonic_ns() - self._waiting_ns
            self._waiting_ns = None


def _utc() -> str:
    return datetime.now(UTC).isoformat()


class ConfiguredBot(BotDriver):
    """真实 BotDriver 仅在创建下一回合时注入赛道预算，恢复走 T12 原路径。"""

    def __init__(
        self,
        connection: sqlite3.Connection,
        game_id: str,
        budget: BudgetConfig,
        elapsed_ms: int,
    ) -> None:
        """每局一个真实驱动与时钟，停机时间不消耗回合预算。"""
        self._configured_budget = budget
        self._game_clock = _Clock(elapsed_ms)
        clock = BotClock(self._game_clock.now, _utc, self._game_clock.wait)
        super().__init__(connection, game_id, clock)

    def begin_capacity_wait(self) -> None:
        """只冻结获取供应商容量的精确等待区间；不写普通排队事件。"""
        self._game_clock.begin_capacity_wait()
        self.budget.suspend()

    def finish_capacity_wait(self) -> None:
        """恢复到等待前的单调读数；暂停局的正式 resume 仍由生命周期负责。"""
        self._game_clock.finish_capacity_wait()
        if self.engine.state.status == GameStatus.PLAYING:
            self.budget.resume()

    def context(self, state: GameState) -> ExecutionContext:
        """保留 T12 的结算/恢复；下一回合初值消费 YAML 的完整预算。"""
        context = super().context(state)
        if state.turn_open:
            return context
        initial = self._configured_budget.snapshot()
        self.budget = TurnBudget(self._game_clock.now, initial)
        return replace(
            context,
            budget=initial,
            deadline_ms=context.game_clock_ms + initial.time_left_ms,
            fault=None,
        )


async def bot_step(driver: BotDriver, agent: AgentConfig) -> None:
    """选手只接收真实驱动给出的合法动作，不共享局间会话或全知状态。"""
    if agent.provider != "bot":
        raise ConfigError("供应商驱动尚未接入；本入口不执行付费调用")
    if agent.model_id == "greedy":
        await driver.step(greedy_bot)
        return
    if agent.model_id != "random":
        raise ConfigError("bot model_id 只支持 random/greedy")
    # 从持久化历史长度恢复有限选择源；不使用跨局 RNG 或隐藏手牌。
    position = len(driver.engine.state.history) + 1

    def policy(moves: tuple[Move, ...]) -> Decision:
        return random_bot(moves, lambda size: (position * 2654435761) % size)

    await driver.step(policy)
