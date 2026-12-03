"""server 每席稳定窄门与每局唯一循环；只复用公开 B1 账户及 T20 驱动。"""

import asyncio
import logging
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import Literal

from pydantic import TypeAdapter

from pkddz.agents import (
    AgentFault,
    BaseAgent,
    DriverPolicy,
    PlayerBoundary,
    PlayerToolBoundary,
    ToolInvocation,
    ToolResult,
    TurnOutcome,
    TurnRuntime,
)
from pkddz.engine import (
    GameBoundaryError,
    GameState,
    GameStatus,
    Seat,
    build_observation,
)
from pkddz.server.runtime.runtime_registry import GameRuntime
from pkddz.store import JsonObject

type AgentFactory = Callable[[GameRuntime, Seat, PlayerBoundary], BaseAgent | None]

_LOGGER = logging.getLogger(__name__)
_OBSERVATION = TypeAdapter(JsonObject)


class _SeatBoundaryGate:
    """只向 agent 提供窄协议；可变绑定与暂停见证完全属于 server。"""

    def __init__(self, driver: "GameDriver", seat: Seat) -> None:
        self.driver = driver
        self.seat = seat
        self.bridge: PlayerToolBoundary | None = None
        self.running = False
        self.outcome: TurnOutcome | None = None
        self.owned_suspension_seq: int | None = None
        self.owned_runtime: TurnRuntime | None = None

    def _target(self) -> PlayerToolBoundary:
        if self.bridge is None:
            raise GameBoundaryError("玩家边界尚未绑定当前回合")
        return self.bridge

    def rebind(self, turn: TurnRuntime) -> None:
        """仅唯一循环在 run_turn 调用间同步换绑；取消/未决回合不能换桥。"""
        if asyncio.current_task() is not self.driver.task or self.running:
            raise GameBoundaryError("只能由唯一空闲驱动换绑")
        if self.bridge is not None:
            if self.bridge.turn_id == turn.turn_id:
                self._validate(self.bridge, turn)
                return
            if self.outcome != TurnOutcome.ACCEPTED or self.owned_runtime is not None:
                raise GameBoundaryError("上回合尚未完整接受，禁止换绑")
        bridge = self.driver.runtime.boundary()
        self._validate(bridge, turn)
        self.bridge = bridge
        self.outcome = None

    def _validate(self, bridge: PlayerToolBoundary, turn: TurnRuntime) -> None:
        runtime = self.driver.runtime
        session = bridge.session
        state = runtime.engine.state
        if (
            state.turn is None
            or not state.turn_open
            or state.status != GameStatus.PLAYING
            or (session.game_id, session.seat, bridge.turn_id)
            != (runtime.engine.game_id, self.seat, turn.turn_id)
            or state.next_seat is not self.seat
            or state.turn.payload.turn_id != turn.turn_id
            or turn is not runtime.turn_runtime()
            or session.tools is not runtime.tools
            or session.tools.engine is not runtime.engine
            or session.tools.connection is not runtime.database.connection
            or session.tools.connection is not runtime.engine.connection
            or session.tools.lock is not runtime.tools.lock
            or bridge.budget is not turn.budget
            or bridge.budget is not runtime.tools.turn_budget()
        ):
            raise GameBoundaryError("玩家桥与真实局/座位/回合/账户身份不一致")

    def execution_scope(self) -> AbstractAsyncContextManager[None]:
        """委托原桥的同 Task 可重入工具锁，覆盖完整预算执行事务。"""
        return self._target().execution_scope()

    async def prepare(self, call: ToolInvocation) -> ToolResult | None:
        """委托原桥的 owner 重放与准入预检。"""
        return await self._target().prepare(call)

    async def dispatch(self, call: ToolInvocation) -> ToolResult:
        """委托原桥执行；本门不另设预算或工具实现。"""
        return await self._target().dispatch(call)

    async def fault(self, fault: AgentFault) -> None:
        """始终委托当回合原桥，旧目标不会误罚新回合。"""
        await self._target().fault(fault)

    async def suspend(
        self, detail: str, *, cause: Literal["provider_error", "manual"]
    ) -> None:
        """原桥成功新增暂停才记录见证；RetryRunner 已先冻结原预算。"""
        bridge = self._target()
        async with bridge.execution_scope():
            before = self.driver.runtime.engine.state
            await bridge.suspend(detail, cause=cause)
            after = self.driver.runtime.engine.state
            if before.status == GameStatus.PLAYING and self._is_owned_target(after):
                event = after.events[-1]
                if event.type == "TurnSuspended" and event.seq > before.events[-1].seq:
                    self.owned_suspension_seq = event.seq
                    self.owned_runtime = self.driver.runtime.turn_runtime()

    def _is_owned_target(self, state: GameState) -> bool:
        bridge = self._target()
        return (
            state.status == GameStatus.SUSPENDED
            and state.turn is not None
            and state.turn_open
            and state.turn.payload.turn_id == bridge.turn_id
            and state.next_seat is self.seat
            and self.driver.runtime.turn_runtime().budget is bridge.budget
        )

    def owns_suspension(self) -> bool:
        """用公开事实与原账户见证判定归属；原桥恢复时还会权威复核。"""
        state = self.driver.runtime.engine.state
        return (
            self.bridge is not None
            and self.owned_runtime is not None
            and self._is_owned_target(state)
            and self.owned_runtime is self.driver.runtime.turn_runtime()
            and state.events[-1].type == "TurnSuspended"
            and state.events[-1].seq == self.owned_suspension_seq
        )

    async def resume(self) -> None:
        """只有原桥成功恢复至 PLAYING 才清除本门见证。"""
        bridge = self._target()
        async with bridge.execution_scope():
            owned = self.owns_suspension()
            await bridge.resume()
            if owned and self.driver.runtime.engine.state.status == GameStatus.PLAYING:
                self.owned_suspension_seq = None
                self.owned_runtime = None


class GameDriver:
    """可变的单局任务槽与每席历史；控制串行仍只用 runtime.control_lock。"""

    def __init__(
        self,
        runtime: GameRuntime,
        factory: AgentFactory,
        policy: DriverPolicy,
        can_run: Callable[[], bool],
    ) -> None:
        """所有依赖显式注入；不创建第二引擎、账户或每局控制锁。"""
        self.runtime = runtime
        self.factory = factory
        self.policy = policy
        self.can_run = can_run
        self.task: asyncio.Task[GameState] | None = None
        self.manual_hold = False
        self.isolated = False
        self.target_turn_id: int | None = None
        self.gates: dict[Seat, _SeatBoundaryGate] = {}
        self.agents: dict[Seat, BaseAgent | None] = {}

    def is_active(self) -> bool:
        """以真实 done 为准保留任务强引用；自然结束才解除隔离。"""
        if self.task is None:
            return False
        if self.task.done():
            self.isolated = False
            return False
        return True

    def launch(self) -> asyncio.Task[GameState]:
        """控制器完成准入后同步填入唯一任务槽，不留第二驱动窗口。"""
        if self.is_active() or self.manual_hold or not self.can_run():
            raise GameBoundaryError("驱动正在执行、被保持或正在关闭")
        state = self.runtime.engine.state
        if state.status not in (GameStatus.DEALT, GameStatus.PLAYING):
            raise GameBoundaryError("驱动需要 DEALT 或 PLAYING 状态")
        self.target_turn_id = None
        if state.turn is not None and state.turn_open:
            self.target_turn_id = state.turn.payload.turn_id
        self.task = asyncio.create_task(self._run())
        self.task.add_done_callback(self._settled)
        return self.task

    def _settled(self, task: asyncio.Task[GameState]) -> None:
        if task is self.task:
            self.isolated = False
        if not task.cancelled() and task.exception() is not None:
            _LOGGER.error("Runtime driver failed; explicit control required")

    def _agent(self, seat: Seat, turn: TurnRuntime) -> BaseAgent | None:
        if seat in self.agents and self.agents[seat] is None:
            return None
        if seat not in self.gates:
            self.gates[seat] = _SeatBoundaryGate(self, seat)
        gate = self.gates[seat]
        gate.rebind(turn)
        if seat not in self.agents:
            agent = self.factory(self.runtime, seat, gate)
            self._validate_agent(agent, seat)
            self.agents[seat] = agent
        return self.agents[seat]

    def _validate_agent(self, agent: BaseAgent | None, seat: Seat) -> None:
        if agent is None:
            return
        if not isinstance(agent, BaseAgent):
            raise GameBoundaryError("工厂必须返回 BaseAgent 或 None")
        identity = agent.audit.config.identity
        if (identity.game_id, identity.seat) != (
            self.runtime.engine.game_id,
            seat,
        ) or agent.audit.config.connection is not self.runtime.database.connection:
            raise GameBoundaryError("工厂驱动的固定局/座位/数据库不一致")

    async def _run(self) -> GameState:
        if self.runtime.engine.state.status == GameStatus.DEALT:
            await self.runtime.start()
        while self._can_continue():
            outcome = await self._turn()
            # 通知只能在 run_turn 完整返回、所有工具锁已释放后等待。
            await self.runtime.engine.drain_notifications()
            if outcome != TurnOutcome.ACCEPTED:
                break
        return self.runtime.engine.state

    def _can_continue(self) -> bool:
        return (
            self.runtime.engine.state.status == GameStatus.PLAYING
            and not self.manual_hold
            and self.can_run()
        )

    async def _turn(self) -> TurnOutcome | None:
        runtime = self.runtime
        turn = runtime.turn_runtime()
        self.target_turn_id = turn.turn_id
        seat = runtime.engine.state.next_seat
        agent = self._agent(seat, turn)
        if agent is None:
            return None
        observation = build_observation(
            runtime.engine.state, seat, budget=turn.budget.snapshot()
        )
        gate = self.gates[seat]
        gate.running = True
        gate.outcome = None
        try:
            gate.outcome = await agent.run_turn(
                turn, _OBSERVATION.validate_python(observation), self.policy
            )
        finally:
            gate.running = False
        return gate.outcome

    def suspension_owner(self) -> BaseAgent | None:
        """只返回 gate 公开见证仍匹配的本席 agent。"""
        seat = self.runtime.engine.state.next_seat
        gate = self.gates.get(seat)
        if gate is None or not gate.owns_suspension():
            return None
        return self.agents.get(seat)
