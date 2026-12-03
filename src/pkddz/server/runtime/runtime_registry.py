"""server 单主运行时组装：持整库租约，每局共用真实引擎、工具及回合账户。"""

import asyncio
import sqlite3
from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path

from pkddz.agents import (
    LifecycleBinding,
    PlayerSession,
    PlayerToolBoundary,
    PlayerTools,
    TurnRuntime,
)
from pkddz.engine import (
    AfterCommit,
    Budget,
    Event,
    ExecutionContext,
    GameBoundaryError,
    GameEngine,
    GameState,
    GameStatus,
    MillisecondClock,
    Seat,
    TurnBudget,
)
from pkddz.server.http.ws import SyncHub
from pkddz.server.runtime.runtime_lifecycle import RuntimeToolLifecycle
from pkddz.store import StoreError, read_llm_calls
from pkddz.tournament import (
    BoundDatabase,
    ConfigError,
    open_existing_track_database,
    runner_lease,
)

_INITIAL = Budget(time_left_ms=120000, queries_left=16, submits_left=2)


def _require_attachable(state: GameState, database: BoundDatabase) -> None:
    if state.status == GameStatus.SUSPENDED:
        raise GameBoundaryError("启动前暂停无本活体运行时所有权，禁止恢复")
    if state.status != GameStatus.PLAYING:
        return
    if not state.turn_open or state.turn is None or state.events[-1] != state.turn:
        raise GameBoundaryError("重启遗留中段回合禁止重建账户")
    try:
        calls = read_llm_calls(database.connection, state.created.game_id)
    except StoreError as error:
        raise GameBoundaryError("重启遗留不完整审计禁止重建账户") from error
    if any(call.turn_id == state.turn.payload.turn_id for call in calls):
        raise GameBoundaryError("重启遗留回合审计禁止重建账户")


class GameRuntime:
    """一局唯一 engine/tools/session；B1 只接受空闲或外部工具回合控制。"""

    def __init__(
        self,
        database: BoundDatabase,
        game_id: str,
        clock: MillisecondClock,
        utc: Callable[[], str],
        after_commit: AfterCommit,
    ) -> None:
        """组装唯一账户提供者；初次附着只接受干净活动回合或发牌/只读状态。"""
        self.database = database
        self._clock = clock
        self._utc = utc
        self._turns: dict[tuple[int, Seat], TurnRuntime] = {}
        self.control_lock = asyncio.Lock()
        self.manual_suspension_seq: int | None = None
        self.engine = GameEngine(
            database.connection, game_id, self.context, after_commit=after_commit
        )
        self._paused_ms = 0
        self._clock_synced_seq = self.engine.state.events[-1].seq
        self._active_pause_raw: int | None = None
        self._suspend_raw: dict[int, int] = {}
        self._resume_raw: dict[int, int] = {}
        _require_attachable(self.engine.state, database)
        self.tools = PlayerTools(database.connection, self.engine, self.budget_for)
        self.sessions = {seat: self.tools.session(seat) for seat in Seat}

    def turn_runtime(self) -> TurnRuntime:
        """返回真实当前开放 (turn, seat) 唯一账户；无开放回合则拒绝。"""
        self.tools.validate()
        return self._turn_for(self.engine.state)

    def _turn_for(self, state: GameState) -> TurnRuntime:
        if state.turn is None or not state.turn_open:
            raise GameBoundaryError("账户需要当前开放回合")
        key = (state.turn.payload.turn_id, state.next_seat)
        if key not in self._turns:
            self._turns[key] = TurnRuntime(
                key[0], self._clock, state.turn.payload.budget
            )
        return self._turns[key]

    def budget_for(self, state: GameState) -> TurnBudget:
        """工具与引擎快照共用此对象，不依据事件再次创建账户。"""
        return self._turn_for(state).budget

    def context(self, state: GameState) -> ExecutionContext:
        """生成可信快照；未提交的新回合草稿不提前创建可变账户。"""
        now = self._clock()
        self._sync_clock(state, now)
        budget = _INITIAL
        account = None
        if state.turn_open:
            account = self.budget_for(state)
            budget = account.snapshot()
        return ExecutionContext(
            ts=self._utc(),
            game_clock_ms=self._game_clock(state, now),
            deadline_ms=now + budget.time_left_ms,
            budget=budget,
            account=account,
        )

    def _sync_clock(self, state: GameState, raw_now: int) -> None:
        """仅已提交暂停/恢复结算偏移；草稿 raw 按 seq 绑定，回滚重试覆盖。"""
        for event in state.events:
            if event.seq <= self._clock_synced_seq:
                continue
            if event.type == "TurnSuspended":
                self._active_pause_raw = self._suspend_raw.pop(event.seq, raw_now)
            if event.type == "TurnResumed" and self._active_pause_raw is not None:
                resumed_raw = self._resume_raw.pop(event.seq, raw_now)
                self._paused_ms += max(0, resumed_raw - self._active_pause_raw)
                self._active_pause_raw = None
        last_seq = state.events[-1].seq
        self._suspend_raw = {
            seq: raw for seq, raw in self._suspend_raw.items() if seq > last_seq
        }
        self._resume_raw = {
            seq: raw for seq, raw in self._resume_raw.items() if seq > last_seq
        }
        self._clock_synced_seq = last_seq

    def _game_clock(self, state: GameState, raw_now: int) -> int:
        """演出时钟扣除本局暂停；预算及 deadline 始终使用未冻结 raw 时钟。"""
        if state.status == GameStatus.SUSPENDED:
            self._resume_raw[len(state.events)] = raw_now
            return state.events[-1].game_clock_ms
        self._suspend_raw[len(state.events)] = raw_now
        return max(raw_now - self._paused_ms, state.events[-1].game_clock_ms)

    def lifecycle(self) -> RuntimeToolLifecycle:
        """绑定当前回合的七个原始身份值，供可信进程内 PlayerToolBoundary 使用。"""
        runtime = self.turn_runtime()
        return RuntimeToolLifecycle(
            LifecycleBinding(
                self.engine.game_id,
                runtime.turn_id,
                self.engine.state.next_seat,
                self.engine,
                self.database.connection,
                self.tools.lock,
                runtime.budget,
            )
        )

    def boundary(self) -> PlayerToolBoundary:
        """建立共享现有工具锁和预算的窄桥，不启动或控制任何 BaseAgent。"""
        lifecycle = self.lifecycle()
        return PlayerToolBoundary(
            self.sessions[lifecycle.binding.seat], lifecycle.binding.budget, lifecycle
        )

    async def start(self) -> GameState:
        """串行开始 DEALT 首回合；终局和其它未准入状态由引擎拒绝。"""
        async with self.control_lock, self.tools.acquire_lock():
            self.tools.validate()
            state = await self.engine.start()
        await self.engine.drain_notifications()
        return state

    async def suspend_manual(self) -> GameState:
        """暂停空闲/外部回合，冻结预算后写事实；只认本控制器的暂停序号。"""
        async with self.control_lock, self.tools.acquire_lock():
            previous = self.engine.state
            state = await self.suspend_manual_locked()
            if state is previous:
                return state
        await self.engine.drain_notifications()
        return state

    async def suspend_manual_locked(self) -> GameState:
        """调用方已持 control 与工具锁；复用原冻结预算→持久事实→登记顺序。"""
        self.tools.validate()
        state = self.engine.state
        if state.status == GameStatus.SUSPENDED:
            self._require_manual_owner()
            return state
        runtime = self.turn_runtime()
        runtime.budget.suspend()
        try:
            return await self.engine.suspend(runtime.turn_id, "manual", "manual")
        finally:
            self._settle_manual_suspend(runtime)

    def _settle_manual_suspend(self, runtime: TurnRuntime) -> None:
        if self.engine.state.status == GameStatus.SUSPENDED:
            self.manual_suspension_seq = self.engine.state.events[-1].seq
        else:
            runtime.budget.resume()

    def _require_manual_owner(self) -> None:
        if self.manual_suspension_seq != self.engine.state.events[-1].seq:
            raise GameBoundaryError("当前暂停不属于本运行时手动控制器")

    async def resume_manual(self) -> GameState:
        """校验暂停末尾事实的归属，先恢复引擎再恢复同一预算账户。"""
        async with self.control_lock, self.tools.acquire_lock():
            is_idempotent = (
                self.engine.state.status == GameStatus.PLAYING
                and self.manual_suspension_seq is None
            )
            state = await self.resume_manual_locked()
            if is_idempotent:
                return state
        await self.engine.drain_notifications()
        return state

    async def resume_manual_locked(self) -> GameState:
        """调用方已持 control 与工具锁；原 seq 核验及同账户恢复保持不变。"""
        self.tools.validate()
        runtime = self.turn_runtime()
        state = self.engine.state
        if state.status == GameStatus.PLAYING and self.manual_suspension_seq is None:
            return state
        self._require_manual_owner()
        state = await self.engine.resume(runtime.turn_id)
        runtime.budget.resume()
        self.manual_suspension_seq = None
        return state


class RuntimeRegistry:
    """持可信 BoundDatabase 的整生命周期 runner_lease；协作 pkddz 跨进程互斥。"""

    def __init__(
        self, database: BoundDatabase, clock: MillisecondClock, utc: Callable[[], str]
    ) -> None:
        """取得整库租约并接管绑定连接；失败不关闭调用者传入的连接。"""
        self.database = database
        self._clock = clock
        self._utc = utc
        self._lease = ExitStack()
        self._lease.enter_context(runner_lease(database))
        self._games: dict[str, GameRuntime] = {}
        self._hub: SyncHub | None = None
        self._closing = False
        self._close_lock = asyncio.Lock()
        self._closed = False

    @classmethod
    def open(
        cls, path: Path, clock: MillisecondClock, utc: Callable[[], str]
    ) -> "RuntimeRegistry":
        """只打开已有当前库；建连/租约失败关闭新连接，不创建库或隐式迁移。"""
        database = open_existing_track_database(path)
        try:
            return cls(database, clock, utc)
        except (ConfigError, OSError, sqlite3.Error):
            database.close()
            raise

    def bind_hub(self, hub: SyncHub) -> None:
        """绑定 create_app 唯一实际 hub，同对象幂等，另一 hub 一律拒绝。"""
        self._require_open()
        if self._hub is not None and self._hub is not hub:
            raise GameBoundaryError("运行时已绑定另一 SyncHub")
        self._hub = hub

    def _require_open(self) -> None:
        if self._closing or self._closed:
            raise GameBoundaryError("运行时注册表正在关闭或已关闭")

    def game(self, game_id: str) -> GameRuntime:
        """按真实局 ID 取得唯一运行时；需先完成显式 hub 绑定。"""
        self._require_open()
        if self._hub is None:
            raise GameBoundaryError("运行时尚未绑定 SyncHub")
        if game_id not in self._games:
            self._games[game_id] = GameRuntime(
                self.database, game_id, self._clock, self._utc, self._publish
            )
        return self._games[game_id]

    def session(self, game_id: str, seat: Seat) -> PlayerSession:
        """提供 T22 PlayerAccess 所需的固定 session，与进程内工具共享身份。"""
        if not isinstance(seat, Seat):
            raise GameBoundaryError("玩家会话需要可信 Seat")
        return self.game(game_id).sessions[seat]

    def active_budget(self, game_id: str) -> Budget | None:
        """只读已附着局的开放回合账户快照；不为历史查询附着新运行时。"""
        game = self._games.get(game_id)
        if game is None or not game.engine.state.turn_open:
            return None
        return game.turn_runtime().budget.snapshot()

    async def _publish(self, state: GameState, events: tuple[Event, ...]) -> None:
        del events
        if self._hub is None:
            raise GameBoundaryError("运行时尚未绑定 SyncHub")
        await self._hub.publish_committed(state)

    async def suspend_manual(self, game_id: str) -> GameState:
        """委托该局手动暂停，不启动 BaseAgent 驱动。"""
        return await self.game(game_id).suspend_manual()

    async def resume_manual(self, game_id: str) -> GameState:
        """委托该活体运行时拥有的暂停恢复。"""
        return await self.game(game_id).resume_manual()

    async def close(self) -> None:
        """封闭准入后排空通知并关闭连接、释放租约；取消后可重试。

        调用方须先停止持续写者并排干已开始的入口；已暴露的 runtime/session/engine
        不受 registry 准入门约束，本接口不强制停止 BaseAgent 或任意新提交。
        """
        if self._closed:
            return
        # 首个 await 前封闭准入；取消等待不重开，保证待关闭集合保持稳定。
        self._closing = True
        async with self._close_lock:
            if self._closed:
                return
            for game in self._games.values():
                await game.engine.drain_notifications()
            # 专用关闭锁不与任何工具/引擎锁嵌套，且租约保持至实际连接关闭。
            self.database.close()
            self._lease.close()
            self._closed = True
