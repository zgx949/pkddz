"""agents 层单次供应商尝试：超时守卫、时间归责和真实持久日志。"""

import asyncio
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass

from pkddz.agents.audit.agent_logging import AttemptRecord, CallAudit
from pkddz.agents.audit.agent_messages import model_object, object_copy, safe_json
from pkddz.agents.runtime.agent_clock import (
    TurnRuntime,
    await_player_deadline,
    provider_deadline,
)
from pkddz.agents.runtime.agent_submission import DEFAULT_SUBMISSION, SubmissionBinding
from pkddz.agents.runtime.agent_types import (
    AgentFault,
    Provider,
    ProviderFailure,
    ProviderRequest,
    ProviderResponse,
    RetryableProviderError,
    ToolInvocation,
)
from pkddz.store import JsonObject


@dataclass(frozen=True)
class ModelSettings:
    """T19 提示词和 T17 原生工具 schema 由组装方显式注入。"""

    params: JsonObject
    tools: tuple[JsonObject, ...]
    initial_messages: tuple[JsonObject, ...]
    submission_binding: SubmissionBinding = DEFAULT_SUBMISSION
    public_context: Callable[[], tuple[JsonObject, ...]] | None = None
    fallback: Callable[[JsonObject], ToolInvocation] | None = None


@dataclass(frozen=True)
class ProviderBindings:
    """一个独立座位会话所需的供应商与审计依赖。"""

    provider: Provider
    audit: CallAudit
    settings: ModelSettings
    new_id: Callable[[], str]


class ProviderCalls:
    """单回合供应商调用，无后台任务；取消等待其真实执行收尾。"""

    def __init__(self, bindings: ProviderBindings, runtime: TurnRuntime) -> None:
        """每次构造固定一个回合，逻辑请求由 complete 的调用者提供。"""
        self.bindings = bindings
        self.runtime = runtime
        self._pending: AttemptRecord | None = None

    async def complete(
        self, request_id: str, messages: tuple[JsonObject, ...]
    ) -> ProviderResponse:
        """先保留真实响应/异常与attempt；审计失败后继续此事实，不再请求模型。"""
        if self._pending is None:
            await self._start(self._request(request_id, messages))
        record = self._pending
        if record is None:
            raise RuntimeError("没有待完成供应商事实")
        self._audit()
        self._pending = None
        if record.error is not None:
            raise record.error
        if record.response is None:
            raise RuntimeError("供应商尝试没有结果")
        return record.response

    async def _start(self, request: ProviderRequest) -> None:
        try:
            await self._capture(request)
        finally:
            self._audit()

    def _audit(self) -> None:
        record = self._pending
        if record is None:
            return
        try:
            self.bindings.audit.append(self.runtime.turn_id, record)
        finally:
            if isinstance(record.error, asyncio.CancelledError):
                self._pending = None
                raise record.error
        if record.error is not None:
            self._pending = None

    async def _capture(self, request: ProviderRequest) -> None:
        clock = self.runtime.clock
        left = self.runtime.budget.snapshot().time_left_ms
        if left == 0:
            raise AgentFault("timeout")
        started, ts = clock.raw(), self.bindings.audit.config.timestamp()
        self.runtime.budget.begin_timing(request.attempt_id)
        try:
            response = await self._guarded(deepcopy(request), left)
        except BaseException as error:
            self._pending = AttemptRecord(
                request, None, clock.raw() - started, ts, error
            )
            self._finish(request.attempt_id, error)
            raise
        self._pending = AttemptRecord(
            request, deepcopy(response), clock.raw() - started, ts
        )
        self._finish(request.attempt_id, None)

    def _finish(self, attempt: str, error: BaseException | None) -> None:
        is_platform = isinstance(error, RetryableProviderError)
        self.runtime.budget.finish_timing(attempt, platform_failure=is_platform)
        if is_platform:
            self.runtime.budget.suspend()

    async def _guarded(
        self, request: ProviderRequest, remaining_ms: int
    ) -> ProviderResponse:
        if self.bindings.settings.fallback is None:
            return await await_player_deadline(
                lambda: self.bindings.provider.complete(request), remaining_ms
            )
        with provider_deadline(max(1, remaining_ms - 50)) as deadline:
            return await self._timed_model(request, deadline)

    async def _timed_model(
        self, request: ProviderRequest, deadline: float
    ) -> ProviderResponse:
        guard = asyncio.timeout_at(deadline)
        try:
            async with guard:
                return await self.bindings.provider.complete(request)
        except TimeoutError:
            if not guard.expired():
                raise
        raise RetryableProviderError(
            ProviderFailure.NETWORK, "模型调用超时，本回合保底"
        )

    def _request(
        self, request_id: str, messages: tuple[JsonObject, ...]
    ) -> ProviderRequest:
        bindings = self.bindings
        secrets = bindings.audit.config.secrets
        return ProviderRequest(
            request_id=request_id,
            attempt_id=bindings.new_id(),
            model_id=bindings.audit.config.identity.model_id,
            params=object_copy(safe_json(bindings.settings.params, secrets)),
            messages=tuple(model_object(message, secrets) for message in messages),
            tools=tuple(
                object_copy(safe_json(tool, secrets))
                for tool in bindings.settings.tools
            ),
        )
