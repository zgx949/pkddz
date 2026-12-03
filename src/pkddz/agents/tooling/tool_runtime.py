"""T17 实例级可信绑定、回合账户钉扎和按 Task 身份隔离的可重入局锁。"""

import asyncio
import sqlite3
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from pkddz.agents.tooling.tool_accounts import validate_remaining
from pkddz.engine import GameBoundaryError, GameEngine, GameState, TurnBudget
from pkddz.store import read_events

type BudgetProvider = Callable[[GameState], TurnBudget]


class ToolRuntime:
    """一个 PlayerTools 的绑定和锁状态，没有全局注册表或继承的持锁权。"""

    def __init__(
        self,
        connection: sqlite3.Connection,
        engine: GameEngine,
        provider: BudgetProvider,
    ) -> None:
        """真实连接身份必须一致；开放回合两次取值立即检出 fresh provider。"""
        if (
            connection is not engine.connection
            or engine.state.created.game_id != engine.game_id
        ):
            raise GameBoundaryError("引擎和连接必须属于同一真实事件流对象")
        self._engine = engine
        self._connection = connection
        self._game_id = engine.game_id
        self._provider = provider
        self._budgets: dict[tuple[int, int], TurnBudget] = {}
        self._lock = asyncio.Lock()
        self._lock_owner: asyncio.Task[object] | None = None
        self._lock_depth = 0
        if engine.state.turn_open:
            self.budget()
            self.budget()

    @property
    def engine(self) -> GameEngine:
        """固定真实引擎，只读。"""
        return self._engine

    @property
    def connection(self) -> sqlite3.Connection:
        """固定真实连接，只读。"""
        return self._connection

    @property
    def game_id(self) -> str:
        """固定局，只读。"""
        return self._game_id

    @property
    def lock(self) -> asyncio.Lock:
        """唯一执行锁，只读，供可信生命周期绑定检查。"""
        return self._lock

    def validate(self) -> None:
        """每次边界访问固定引擎/真实连接/局，不以内容相等替代 is。"""
        if (
            self.engine.connection is not self.connection
            or self.engine.game_id != self.game_id
            or self.engine.state.created.game_id != self.game_id
        ):
            raise GameBoundaryError("可信运行时的引擎绑定已经变化")
        if not _is_current(self.engine, self.connection):
            raise GameBoundaryError("引擎已关闭或其事件前缀已过期")

    def budget(self) -> TurnBudget:
        """当前开放回合只能对应同一个真实 T11 账户，恢复或替换不得静默刷新。"""
        self.validate()
        state = self.engine.state
        if state.turn is None or not state.turn_open:
            raise GameBoundaryError("实时账户需要开放回合")
        budget = self._provider(state)
        if not isinstance(budget, TurnBudget):
            raise GameBoundaryError("预算提供者必须返回真实 TurnBudget")
        witness = self.engine.context_account(state)
        if witness is None or witness is not budget:
            raise GameBoundaryError("工具账户与引擎 context 的身份见证不一致")
        key = (state.turn.payload.turn_id, int(state.turn.payload.seat))
        if key not in self._budgets:
            validate_remaining(state, budget.snapshot())
            self._budgets[key] = budget
        previous = self._budgets[key]
        if previous is not budget:
            raise GameBoundaryError("同一开放回合的唯一预算账户被替换")
        return budget

    @asynccontextmanager
    async def acquire_lock(self) -> AsyncIterator[None]:
        """仅同一个 Task 可重入；子 Task 即使继承上下文也必须排队等锁。"""
        await self._acquire()
        try:
            yield
        finally:
            self._release()

    async def _acquire(self) -> None:
        task = _current_task()
        if task is None:
            raise GameBoundaryError("工具执行锁需要运行中的 Task")
        if self._lock_owner is task:
            self._lock_depth += 1
            return
        await self.lock.acquire()
        self._lock_owner = task
        self._lock_depth = 1

    def _release(self) -> None:
        if self._lock_owner is not _current_task() or self._lock_depth < 1:
            raise GameBoundaryError("只有持锁 Task 可以释放执行租约")
        self._lock_depth -= 1
        if self._lock_depth == 0:
            self._lock_owner = None
            self.lock.release()


def _is_current(engine: GameEngine, connection: sqlite3.Connection) -> bool:
    try:
        events = read_events(connection, engine.game_id)
    except sqlite3.ProgrammingError:
        return False
    return len(events) == len(engine.state.events)


def _current_task() -> asyncio.Task[object] | None:
    try:
        return asyncio.current_task()
    except RuntimeError:
        return None
