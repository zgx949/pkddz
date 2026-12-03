"""T17→T20 可信内部桥：上层 ToolExecution 独占预算结算，不暴露免计费参数。"""

import asyncio
import sqlite3
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Literal, Protocol

from pkddz.agents.audit.agent_errors import safe_boundary
from pkddz.agents.runtime.agent_types import AgentFault, ToolInvocation, ToolResult
from pkddz.agents.tooling.tool_input import (
    INPUT_FAILURE_MESSAGE,
    KnownInputFailureError,
)
from pkddz.agents.tooling.tool_models import (
    SubmitActionFailure,
)
from pkddz.agents.tooling.tool_models import (
    ToolResult as ToolResponseModel,
)
from pkddz.agents.tooling.tools import PlayerSession, _definition
from pkddz.engine import (
    CallOutcome,
    GameBoundaryError,
    GameEngine,
    GameStatus,
    Seat,
    TurnBudget,
)


@dataclass(frozen=True)
class LifecycleBinding:
    """Q022：生命周期的固定内存身份，所有引用必须与真实工具运行时 is 一致。"""

    game_id: str
    turn_id: int
    seat: Seat
    engine: GameEngine
    connection: sqlite3.Connection
    lock: asyncio.Lock
    budget: TurnBudget


class ToolLifecycle(Protocol):
    """可信组装层提供持久化回合控制，fault 须经 T10 ExecutionContext.fault。

    本桥不另开引擎、复制 store 实现或代替比赛时钟；生命周期写者必须与
    PlayerTools 使用同一引擎、连接和账户，调用时已经持有 PlayerTools.lock。
    suspend/resume 在此只操作持久事实；T20 RetryRunner 独占预算暂停/恢复。
    """

    @property
    def binding(self) -> LifecycleBinding:
        """只读身份见证；构造及每个动作前重新核验。"""
        ...

    async def fault(self, fault: AgentFault) -> None:
        """将可信归责交 T10 冻结判罚路径。"""
        ...

    async def suspend(
        self, detail: str, *, cause: Literal["provider_error", "manual"]
    ) -> None:
        """持久化目标回合 TurnSuspended，不切换预算账户。"""
        ...

    async def resume(self) -> None:
        """持久化该控制器自己的 TurnResumed。"""
        ...


class PlayerToolBoundary:
    """一个可信玩家的一个回合桥，结构符合 T20 PlayerBoundary 窄协议。

    此对象只能由组装层交给 BaseAgent；外部玩家调用 PlayerSession.dispatch。
    prepare 不预留预算；dispatch 仅供 ToolExecution 已预留后的内部执行，
    不调用独立入口、不 reserve/commit/rollback。构造时强制账户对象相同。
    """

    def __init__(
        self, session: PlayerSession, budget: TurnBudget, lifecycle: ToolLifecycle
    ) -> None:
        """绑定固定局/座位/回合及可信生命周期控制器。"""
        observed = session.observation()
        if not observed.is_my_turn or session.tools.turn_budget() is not budget:
            raise GameBoundaryError("桥接必须绑定本人当前回合的同一个预算账户")
        self.session = session
        self.budget = budget
        self.turn_id = observed.turn_id
        self._lifecycle = lifecycle
        self._binding = LifecycleBinding(
            session.game_id,
            self.turn_id,
            session.seat,
            session.tools.engine,
            session.tools.connection,
            session.tools.lock,
            budget,
        )
        self._validate_binding()
        self._owns_suspension = False
        self._suspension_seq: int | None = None

    def _is_target(self) -> bool:
        state = self.session.tools.engine.state
        return (
            state.turn is not None
            and state.turn_open
            and state.turn.payload.turn_id == self.turn_id
            and state.next_seat == self.session.seat
        )

    def _require_target(self) -> None:
        self._validate_binding()
        self.session.tools._require_running()
        if not self._is_target() or self.session.tools.turn_budget() is not self.budget:
            raise GameBoundaryError("当前回合或账户已经变化，禁止旧桥执行新调用")

    def _validate_binding(self) -> None:
        self.session.tools.validate()
        binding = getattr(self._lifecycle, "binding", None)
        if not isinstance(binding, LifecycleBinding) or not _same_binding(
            binding, self._binding
        ):
            raise GameBoundaryError("生命周期身份与固定局/回合/座位/引擎/账户不一致")

    def _can_control(self) -> bool:
        self._validate_binding()
        if not self._is_target():
            return False
        try:
            return self.session.tools.turn_budget() is self.budget
        except GameBoundaryError:
            return False

    def execution_scope(self) -> AbstractAsyncContextManager[None]:
        """Q022：跨完整 prepare/reserve/dispatch/settle 的同 Task 可重入租约。"""
        return self.session.tools.acquire_lock()

    async def prepare(self, call: ToolInvocation) -> ToolResult | None:
        """Q016：可信重放/未准入预检先返回，不消耗 T20 的预算 attempt。"""
        return await safe_boundary(
            lambda: self._prepare(call), self.session.tools.secrets
        )

    async def _prepare(self, call: ToolInvocation) -> ToolResult | None:
        async with self.session.tools.acquire_lock():
            self._validate_binding()
            if (
                self._is_target()
                and self.session.tools.turn_budget() is not self.budget
            ):
                raise GameBoundaryError("旧桥的账户已经被替换")
            if call.name == "submit_action":
                try:
                    result = await self.session.tools._preflight(
                        self.session, call.arguments
                    )
                except KnownInputFailureError:
                    return _input_result()
                if result is not None:
                    return self._result(result, call.name)
            self._require_target()
            return None

    async def dispatch(self, call: ToolInvocation) -> ToolResult:
        """内部已预留执行；预算仅由 T20 ToolExecution 结算一次。"""
        return await safe_boundary(
            lambda: self._dispatch(call), self.session.tools.secrets
        )

    async def _dispatch(self, call: ToolInvocation) -> ToolResult:
        async with self.session.tools.acquire_lock():
            self._require_target()
            try:
                result = await self.session.tools._execute(
                    self.session, _definition(call.name), call.arguments
                )
            except KnownInputFailureError:
                return _input_result()
            return self._result(result, call.name)

    def _result(self, result: ToolResponseModel, name: str) -> ToolResult:
        # 结果通过模型白名单序列化，不把内部 GameState 放进模型历史。
        response = result.model_dump(mode="json")
        outcome = CallOutcome.SUCCESS
        if isinstance(result, SubmitActionFailure):
            outcome = CallOutcome.PLAYER_FAILURE
        state = self.session.tools.engine.state
        return ToolResult(
            response=response,
            outcome=outcome,
            accepted=name == "submit_action" and response["ok"] is True,
            terminal=state.status in (GameStatus.FINISHED, GameStatus.FORFEITED),
        )

    async def fault(self, fault: AgentFault) -> None:
        """仅目标仍开放时经可信 T10 控制器判罚，避免误罚下一回合。"""
        async with self.session.tools.acquire_lock():
            if self._can_control():
                await self._lifecycle.fault(fault)

    async def suspend(
        self, detail: str, *, cause: Literal["provider_error", "manual"]
    ) -> None:
        """只暂停自己的开放目标；已有外部暂停不取得恢复权限。"""
        async with self.session.tools.acquire_lock():
            state = self.session.tools.engine.state
            if not self._can_control() or state.status != GameStatus.PLAYING:
                return
            await self._lifecycle.suspend(detail, cause=cause)
            if self.session.tools.engine.state.status != GameStatus.SUSPENDED:
                raise GameBoundaryError("生命周期控制器未持久化暂停")
            self._owns_suspension = True
            self._suspension_seq = self.session.tools.engine.state.events[-1].seq

    async def resume(self) -> None:
        """只恢复本桥拥有的暂停，不能覆盖另一控制器的外部暂停。"""
        async with self.session.tools.acquire_lock():
            if not self._can_control():
                return
            if not self._owns_suspension:
                if self.session.tools.engine.state.status != GameStatus.SUSPENDED:
                    return
                raise GameBoundaryError("本桥不拥有当前暂停")
            if not self._is_target():
                self._owns_suspension = False
                return
            state = self.session.tools.engine.state
            if state.events[-1].seq != self._suspension_seq:
                raise GameBoundaryError("暂停事实已被其它控制器替换")
            await self._lifecycle.resume()
            if self.session.tools.engine.state.status != GameStatus.PLAYING:
                raise GameBoundaryError("生命周期控制器未持久化恢复")
            self._owns_suspension = False


def _same_binding(actual: LifecycleBinding, expected: LifecycleBinding) -> bool:
    return (
        (actual.game_id, actual.turn_id, actual.seat)
        == (expected.game_id, expected.turn_id, expected.seat)
        and isinstance(actual.seat, Seat)
        and type(actual.turn_id) is int
        and actual.engine is expected.engine
        and actual.connection is expected.connection
        and actual.connection is actual.engine.connection
        and actual.lock is expected.lock
        and actual.budget is expected.budget
    )


def _input_result() -> ToolResult:
    return ToolResult(
        response={
            "ok": False,
            "error": "INVALID_TOOL_ARGUMENTS",
            "message": INPUT_FAILURE_MESSAGE,
        },
        outcome=CallOutcome.PLAYER_FAILURE,
    )
