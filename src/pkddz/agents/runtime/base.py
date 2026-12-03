"""T20 agents 层会话驱动：供应商重试、工具纠正、日志和可信判罚边界。"""

import asyncio
from collections import deque
from copy import deepcopy
from dataclasses import dataclass, replace
from enum import StrEnum
from uuid import uuid4

from pydantic import JsonValue

from pkddz.agents.audit.agent_cost import PricingError, Unpriced
from pkddz.agents.audit.agent_errors import safe_boundary, safe_exception
from pkddz.agents.audit.agent_logging import AuditConfig, CallAudit
from pkddz.agents.audit.agent_messages import TOOL_REMINDER, model_object
from pkddz.agents.runtime.agent_calls import (
    ModelSettings,
    ProviderBindings,
    ProviderCalls,
)
from pkddz.agents.runtime.agent_clock import TurnRuntime
from pkddz.agents.runtime.agent_execution import (
    QueuedTool,
    ToolExecution,
    UnsafeToolInputError,
    queue_tool,
)
from pkddz.agents.runtime.agent_retry import RetryRunner
from pkddz.agents.runtime.agent_types import (
    AgentFault,
    ModelCallError,
    PlayerBoundary,
    Provider,
    ProviderResponse,
    ProviderSuspended,
    RetryableProviderError,
    RetryPolicy,
    ToolInvocation,
    ToolResult,
    Wait,
)
from pkddz.engine import BudgetExhaustedError, CallKind, CallOutcome
from pkddz.store import JsonObject

__all__ = [
    "AgentFault",
    "BaseAgent",
    "DriverPolicy",
    "RetryableProviderError",
    "TurnOutcome",
]


class TurnOutcome(StrEnum):
    """内部驱动结果；不是外部玩家工具响应的新字段。"""

    ACCEPTED = "accepted"
    TERMINAL = "terminal"
    FORFEITED = "forfeited"
    SUSPENDED = "suspended"


@dataclass(frozen=True)
class DriverPolicy:
    """指数退避和无真实 sleep 的可注入等待；生产可注入 asyncio.sleep 包装。"""

    retry: RetryPolicy
    wait: Wait


class _Turn:
    """可恢复的单回合驱动进度，保留待执行工具及稳定逻辑请求。"""

    def __init__(
        self,
        runtime: TurnRuntime,
        boundary: PlayerBoundary,
        bindings: ProviderBindings,
        policy: DriverPolicy,
    ) -> None:
        self.runtime = runtime
        if bindings.settings.fallback is not None:
            policy = replace(
                policy,
                retry=replace(
                    policy.retry,
                    max_attempts=min(3, policy.retry.max_attempts),
                    respect_deadline=True,
                ),
            )
        self.retry = RetryRunner(runtime, boundary, policy.retry, policy.wait)
        self.provider = ProviderCalls(bindings, runtime)
        self.tools = ToolExecution(self.retry, bindings.new_id)
        self.pending: deque[QueuedTool] = deque()
        self.request_id: str | None = None
        self.text_count = 0
        self.outcome: TurnOutcome | None = None
        self.accounting_error: PricingError | None = None
        self.input_error: UnsafeToolInputError | None = None
        self.observation: JsonObject = {}


class BaseAgent:
    """每局每座位一个驱动实例；局间禁止复用，不持有全知 GameState。

    同实例仅支持一个 asyncio 事件循环，重入即报错；不同局实例可并发。
    供应商取消后未知耗时照计、工具取消后 UNKNOWN commit，再暂停并重抛。
    供应商必须配合 asyncio 取消；不支持吞掉取消的 SDK 或跨线程强制终止。
    手工恢复调用 resume，继续同回合稳定逻辑请求，不重发已接收工具。
    """

    def __init__(
        self,
        provider: Provider,
        boundary: PlayerBoundary,
        audit: AuditConfig,
        settings: ModelSettings,
    ) -> None:
        """显式注入 T19 初始消息、原生工具 schema 及真实 SQLite 审计。"""
        self.audit = CallAudit(audit)
        self._boundary = boundary
        self._bindings = ProviderBindings(
            provider, self.audit, deepcopy(settings), _new_id
        )
        self._messages = [
            model_object(item, audit.secrets) for item in settings.initial_messages
        ]
        self._public_context_indices: tuple[int, ...] = ()
        self._turn: _Turn | None = None
        self._lock = asyncio.Lock()
        self.suspension_error: BaseException | None = None

    @property
    def history(self) -> tuple[JsonObject, ...]:
        """返回本座位历史的脱敏独立副本，不共享可变容器。"""
        secrets = self.audit.config.secrets
        return tuple(model_object(message, secrets) for message in self._messages)

    async def run_turn(
        self, runtime: TurnRuntime, observation: JsonObject, policy: DriverPolicy
    ) -> TurnOutcome:
        """新回合追加完整玩家观测；同回合恢复保留历史和工具执行进度。"""
        if self._lock.locked():
            raise RuntimeError("同座位驱动不可重入")
        async with self._lock:
            turn = self._activate(runtime, observation, policy)
            return await safe_boundary(
                lambda: self._run_guarded(turn), self.audit.config.secrets
            )

    async def resume(self) -> None:
        """仅由可信人工恢复入口调用；持久状态恢复后再恢复 T11 时钟。"""
        if self._lock.locked() or self._turn is None:
            raise RuntimeError("不能在驱动执行中恢复，或尚无回合")
        if self._turn.accounting_error is not None:
            raise self._turn.accounting_error
        if self._turn.input_error is not None:
            raise self._turn.input_error
        async with self._lock:
            await safe_boundary(self._resume, self.audit.config.secrets)

    async def _resume(self) -> None:
        self.audit.retry_pending()
        if self._turn is None:
            raise RuntimeError("尚无回合")
        await self._turn.retry.resume()

    def _activate(
        self, runtime: TurnRuntime, observation: JsonObject, policy: DriverPolicy
    ) -> _Turn:
        identity = self.audit.config.identity
        if (observation.get("game_id"), observation.get("my_seat")) != (
            identity.game_id,
            int(identity.seat),
        ):
            raise ValueError("观测与固定局/座位不匹配")
        if observation.get("turn_id") != runtime.turn_id:
            raise ValueError("观测回合号不匹配")
        if self._turn is not None and self._turn.runtime is runtime:
            return self._turn
        if observation.get("is_my_turn") is not True:
            raise ValueError("仅可驱动本人的有效回合")
        self._require_next(runtime)
        self._append_public_context()
        message: JsonObject = {"role": "user", "observation": observation}
        self._messages.append(model_object(message, self.audit.config.secrets))
        self._turn = _Turn(runtime, self._boundary, self._bindings, policy)
        self._turn.observation = observation
        return self._turn

    def _append_public_context(self) -> None:
        """Expire old public snapshots without shifting native assistant indices."""
        context = self._bindings.settings.public_context
        if context is None:
            return
        messages = [model_object(item, self.audit.config.secrets) for item in context()]
        for index in self._public_context_indices:
            self._messages[index] = {"role": "user", "content": "公屏历史见最新摘要。"}
        start = len(self._messages)
        self._messages.extend(messages)
        self._public_context_indices = tuple(range(start, len(self._messages)))

    def _require_next(self, runtime: TurnRuntime) -> None:
        if self._turn is None:
            return
        if self._turn.outcome is None or self._turn.retry.is_suspended:
            raise RuntimeError("当前回合未完成，不能更换账户绕过预算")
        if self._turn.outcome != TurnOutcome.ACCEPTED:
            raise RuntimeError("终局后不能开启新回合")
        if runtime.turn_id <= self._turn.runtime.turn_id:
            raise ValueError("新回合号必须递增，不能跨局复用实例")

    async def _run_guarded(self, turn: _Turn) -> TurnOutcome:
        try:
            return await self._drive(turn)
        except AgentFault as fault:
            await self._boundary.fault(fault)
            turn.outcome = TurnOutcome.FORFEITED
            return turn.outcome
        except ProviderSuspended as error:
            self.suspension_error = safe_exception(error, self.audit.config.secrets)
            return TurnOutcome.SUSPENDED
        except BaseException:
            await turn.retry.pause("unconfirmed_execution", cause="manual")
            raise

    async def _drive(self, turn: _Turn) -> TurnOutcome:
        if turn.retry.is_suspended:
            return TurnOutcome.SUSPENDED
        while turn.outcome is None:
            await self._step(turn)
        return turn.outcome

    async def _step(self, turn: _Turn) -> None:
        if turn.pending:
            queued = turn.pending[0]
            result = await turn.tools.execute(queued)
            self._tool_result(queued, result)
            turn.pending.popleft()
            turn.outcome = _tool_outcome(result)
            if turn.outcome is not None:
                self._discard_unexecuted(turn)
            return
        self._check_time(turn)
        if turn.request_id is None:
            turn.request_id = self._bindings.new_id()
        try:
            response = await turn.retry.run(
                lambda: turn.provider.complete(_require_request(turn), self.history)
            )
        except (ModelCallError, ProviderSuspended) as error:
            await self._fallback(turn, error)
            return
        turn.request_id = None
        self._check_time(turn)
        self._receive(turn, response)

    async def _fallback(self, turn: _Turn, error: Exception) -> None:
        fallback = self._bindings.settings.fallback
        if fallback is None:
            raise error
        self.suspension_error = safe_exception(error, self.audit.config.secrets)
        await turn.retry.resume()
        turn.request_id = None
        call = fallback(turn.observation)
        turn.pending.extend(self._queue_response(turn, ProviderResponse(calls=(call,))))
        self._messages.append(
            model_object(
                {
                    "role": "assistant",
                    "content": "本回合本地保底。",
                    "tool_calls": [_model_call(call)],
                },
                self.audit.config.secrets,
            )
        )

    def _check_time(self, turn: _Turn) -> None:
        if turn.runtime.budget.snapshot().time_left_ms == 0:
            raise AgentFault("timeout")

    def _receive(self, turn: _Turn, response: ProviderResponse) -> None:
        if response.usage is None and not isinstance(self.audit.config.price, Unpriced):
            turn.accounting_error = PricingError("供应商未提供 usage，费用不完整")
            raise turn.accounting_error
        queued = self._queue_response(turn, response)
        self._messages.append(
            model_object(
                {
                    "role": "assistant",
                    "content": response.text,
                    "tool_calls": [_model_call(call) for call in response.calls],
                },
                self.audit.config.secrets,
            )
        )
        turn.pending.extend(queued)
        if not response.calls:
            self._no_tool(turn)

    def _queue_response(
        self, turn: _Turn, response: ProviderResponse
    ) -> tuple[QueuedTool, ...]:
        try:
            return tuple(
                queue_tool(
                    call,
                    turn.runtime.turn_id,
                    self._bindings.new_id,
                    secrets=self.audit.config.secrets,
                    submission_binding=self._bindings.settings.submission_binding,
                )
                for call in response.calls
            )
        except UnsafeToolInputError as error:
            turn.input_error = error
            raise

    def _no_tool(self, turn: _Turn) -> None:
        # 03 §6：无工具响应占用一次查询机会；仅提醒一次，不替玩家出牌。
        attempt = self._bindings.new_id()
        budget = turn.runtime.budget
        try:
            budget.reserve(attempt, CallKind.QUERY)
        except BudgetExhaustedError as error:
            raise AgentFault("tool_budget") from error
        budget.commit(
            attempt, CallOutcome.PLAYER_FAILURE, reason="model response without tools"
        )
        turn.text_count += 1
        if turn.text_count > 1:
            raise AgentFault("no_submit")
        self._messages.append({"role": "user", "content": TOOL_REMINDER})

    def _tool_result(self, queued: QueuedTool, result: ToolResult) -> None:
        message: JsonObject = {
            "role": "tool",
            "tool_call_id": queued.call.call_id,
            "name": queued.call.name,
            "result": result.response,
        }
        self._messages.append(model_object(message, self.audit.config.secrets))

    def _discard_unexecuted(self, turn: _Turn) -> None:
        # 已接受提交立即关闭回合。审计保留完整原输出，模型历史只保留实际
        # 执行过的请求，避免下回合留下没有 tool result 的调用。
        discarded = {queued.call.call_id for queued in turn.pending}
        turn.pending.clear()
        for message in reversed(self._messages):
            calls = message.get("tool_calls")
            if isinstance(calls, list):
                message["tool_calls"] = _executed_calls(calls, discarded)
                return


def _new_id() -> str:
    return uuid4().hex


def _require_request(turn: _Turn) -> str:
    if turn.request_id is None:
        raise RuntimeError("尚无逻辑模型请求")
    return turn.request_id


def _model_call(call: ToolInvocation) -> JsonObject:
    return {"id": call.call_id, "name": call.name, "arguments": call.arguments}


def _executed_calls(calls: list[JsonValue], discarded: set[str]) -> list[JsonValue]:
    return [call for call in calls if _is_executed(call, discarded)]


def _is_executed(call: object, discarded: set[str]) -> bool:
    return isinstance(call, dict) and call.get("id") not in discarded


def _tool_outcome(result: ToolResult) -> TurnOutcome | None:
    if result.accepted:
        return TurnOutcome.ACCEPTED
    if result.terminal:
        return TurnOutcome.TERMINAL
    return None
