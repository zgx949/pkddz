"""T17→T20 可信内部桥：上层 ToolExecution 独占预算结算，不暴露免计费参数。"""

from typing import Literal, Protocol

from pydantic import ValidationError

from pkddz.agents.agent_types import AgentFault, ToolInvocation, ToolResult
from pkddz.agents.tool_models import (
    SubmitActionArgs,
    SubmitActionFailure,
)
from pkddz.agents.tool_models import (
    ToolResult as ToolResponseModel,
)
from pkddz.agents.tools import PlayerSession, _definition
from pkddz.engine import CallOutcome, GameBoundaryError, GameStatus, TurnBudget


class ToolLifecycle(Protocol):
    """可信组装层提供持久化回合控制，fault 须经 T10 ExecutionContext.fault。

    本桥不另开引擎、复制 store 实现或代替比赛时钟；生命周期写者必须与
    PlayerTools 使用同一引擎、连接和账户，调用时已经持有 PlayerTools.lock。
    suspend/resume 在此只操作持久事实；T20 RetryRunner 独占预算暂停/恢复。
    """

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
        self.session.tools._require_running()
        if not self._is_target() or self.session.tools.turn_budget() is not self.budget:
            raise GameBoundaryError("当前回合或账户已经变化，禁止旧桥执行新调用")

    async def prepare(self, call: ToolInvocation) -> ToolResult | None:
        """Q016：可信重放/未准入预检先返回，不消耗 T20 的预算 attempt。"""
        async with self.session.tools.lock:
            if call.name == "submit_action":
                try:
                    parameters = SubmitActionArgs.model_validate(call.arguments)
                except ValidationError:
                    return None
                result = await self.session.tools._preflight(self.session, parameters)
                if result is not None:
                    return self._result(result, call.name)
            self._require_target()
            return None

    async def dispatch(self, call: ToolInvocation) -> ToolResult:
        """内部已预留执行；预算仅由 T20 ToolExecution 结算一次。"""
        async with self.session.tools.lock:
            self._require_target()
            result = await self.session.tools._execute(
                self.session, _definition(call.name), call.arguments
            )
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
        async with self.session.tools.lock:
            if self._is_target():
                await self._lifecycle.fault(fault)

    async def suspend(
        self, detail: str, *, cause: Literal["provider_error", "manual"]
    ) -> None:
        """只暂停自己的开放目标；已有外部暂停不取得恢复权限。"""
        async with self.session.tools.lock:
            state = self.session.tools.engine.state
            if not self._is_target() or state.status != GameStatus.PLAYING:
                return
            await self._lifecycle.suspend(detail, cause=cause)
            if self.session.tools.engine.state.status != GameStatus.SUSPENDED:
                raise GameBoundaryError("生命周期控制器未持久化暂停")
            self._owns_suspension = True
            self._suspension_seq = self.session.tools.engine.state.events[-1].seq

    async def resume(self) -> None:
        """只恢复本桥拥有的暂停，不能覆盖另一控制器的外部暂停。"""
        async with self.session.tools.lock:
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
