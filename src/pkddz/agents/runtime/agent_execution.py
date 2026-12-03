"""agents 层已准入工具的 T11 结算；不实现 T17 工具分发或规则。"""

from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from copy import deepcopy
from dataclasses import dataclass
from typing import cast

from pkddz.agents.audit.agent_messages import object_copy, safe_json
from pkddz.agents.runtime.agent_clock import await_player_deadline
from pkddz.agents.runtime.agent_retry import RetryRunner
from pkddz.agents.runtime.agent_submission import DEFAULT_SUBMISSION, SubmissionBinding
from pkddz.agents.runtime.agent_types import (
    AgentFault,
    FaultCause,
    PlayerBoundary,
    RetryableProviderError,
    ToolInvocation,
    ToolResult,
    UncertainExecutionError,
)
from pkddz.engine import BudgetExhaustedError, CallKind, CallOutcome, CallStatus
from pkddz.store import JsonObject


@dataclass(frozen=True)
class QueuedTool:
    """一次模型新调用分配一个逻辑身份，平台重试不改变此对象。"""

    call: ToolInvocation
    request_id: str
    kind: CallKind


class UnsafeToolInputError(ValueError):
    """敏感结构性ID或参数不能交给工具，拒绝而非占位替换制造身份碰撞。"""


def queue_tool(
    call: ToolInvocation,
    turn_id: int,
    new_id: Callable[[], str],
    *,
    secrets: tuple[str, ...] = (),
    submission_binding: SubmissionBinding = DEFAULT_SUBMISSION,
) -> QueuedTool:
    """只为提交补缺失 ID；不新增任何对外字段。"""
    raw: JsonObject = {
        "id": call.call_id,
        "name": call.name,
        "arguments": call.arguments,
    }
    if safe_json(raw, secrets) != raw:
        raise UnsafeToolInputError("工具结构性ID或参数包含凭证，拒绝执行")
    arguments = object_copy(deepcopy(call.arguments))
    kind = CallKind.QUERY
    logical = f"query:{new_id()}"
    if call.name == submission_binding.tool_name:
        kind = CallKind.SUBMIT
        arguments.setdefault(submission_binding.decision_key, turn_id)
        arguments.setdefault("request_id", new_id())
        logical = f"submit:{arguments['request_id']}"
    normalized = ToolInvocation(call.call_id, call.name, arguments)
    return QueuedTool(normalized, logical, kind)


class ToolExecution:
    """每回合串行真实工具执行，缓存仅供内部已结算响应重放。"""

    def __init__(self, runner: RetryRunner, new_id: Callable[[], str]) -> None:
        """重用当前回合真实 T11；不是假预算或假 SQLite。"""
        self.runner = runner
        self.new_id = new_id
        self._results: dict[str, ToolResult] = {}

    async def execute(self, queued: QueuedTool) -> ToolResult:
        """Q016 的可信重放/预检先于预算，不造 DUPLICATE wire 字段。"""
        return await self.runner.run(lambda: self._scoped_attempt(queued))

    async def _scoped_attempt(self, queued: QueuedTool) -> ToolResult:
        # Q022：每次真实尝试重新预检；结算后先退租，再进入暂停/退避/恢复。
        async with _execution_scope(self.runner.boundary):
            prepared = await self.runner.boundary.prepare(queued.call)
            if prepared is not None:
                return prepared
            return await self._attempt(queued)

    async def _attempt(self, queued: QueuedTool) -> ToolResult:
        attempt = self.new_id()
        budget = self.runner.runtime.budget
        try:
            reservation = budget.reserve(
                attempt, queued.kind, request_id=queued.request_id
            )
        except BudgetExhaustedError as error:
            raise AgentFault(
                _exhausted_cause(budget.snapshot().time_left_ms)
            ) from error
        if reservation.status == CallStatus.COMMITTED:
            return await self._cached(queued)
        return await self._dispatch(queued, attempt)

    async def _dispatch(self, queued: QueuedTool, attempt: str) -> ToolResult:
        budget = self.runner.runtime.budget
        try:
            result = await await_player_deadline(
                lambda: self.runner.boundary.dispatch(queued.call),
                budget.snapshot().time_left_ms,
            )
            if not isinstance(result, ToolResult):
                raise TypeError("可信工具边界必须返回 ToolResult")
        except RetryableProviderError as error:
            budget.rollback(attempt, reason=error.kind.value)
            raise
        except AgentFault:
            budget.commit(attempt, CallOutcome.PLAYER_FAILURE, reason="trusted fault")
            raise
        except BaseException:
            # Q015：取消/未知异常不擅自退款，也不能留下 RESERVED。
            budget.commit(attempt, CallOutcome.UNKNOWN, reason="unconfirmed execution")
            raise
        budget.commit(attempt, result.outcome, reason="trusted tool result")
        self._results[queued.request_id] = result
        return result

    async def _cached(self, queued: QueuedTool) -> ToolResult:
        if queued.request_id not in self._results:
            prepared = await self.runner.boundary.prepare(queued.call)
            if prepared is None:
                raise UncertainExecutionError("须由可信工具边界恢复未知执行的缓存")
            self._results[queued.request_id] = prepared
        return self._results[queued.request_id]


@asynccontextmanager
async def _empty_scope() -> AsyncIterator[None]:
    yield


def _execution_scope(boundary: PlayerBoundary) -> AbstractAsyncContextManager[None]:
    scope = getattr(boundary, "execution_scope", None)
    if scope is None:
        return _empty_scope()
    if not callable(scope):
        raise TypeError("执行租约必须是异步上下文工厂")
    return cast("Callable[[], AbstractAsyncContextManager[None]]", scope)()


def _exhausted_cause(time_left_ms: int) -> FaultCause:
    if time_left_ms == 0:
        return "timeout"
    return "tool_budget"
