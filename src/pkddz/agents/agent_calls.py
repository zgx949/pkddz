"""agents 层单次供应商尝试：超时守卫、时间归责和真实持久日志。"""

from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass

from pkddz.agents.agent_clock import TurnRuntime, await_player_deadline
from pkddz.agents.agent_logging import AttemptRecord, CallAudit
from pkddz.agents.agent_messages import model_object, object_copy, safe_json
from pkddz.agents.agent_types import (
    AgentFault,
    Provider,
    ProviderRequest,
    ProviderResponse,
    RetryableProviderError,
)
from pkddz.store import JsonObject


@dataclass(frozen=True)
class ModelSettings:
    """T19 提示词和 T17 原生工具 schema 由组装方显式注入。"""

    params: JsonObject
    tools: tuple[JsonObject, ...]
    initial_messages: tuple[JsonObject, ...]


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

    async def complete(
        self, request_id: str, messages: tuple[JsonObject, ...]
    ) -> ProviderResponse:
        """执行一个实际 attempt，未知异常累计时间且原样传播。"""
        request = self._request(request_id, messages)
        clock = self.runtime.clock
        left = self.runtime.budget.snapshot().time_left_ms
        if left == 0:
            raise AgentFault("timeout")
        started, ts = clock.raw(), self.bindings.audit.config.timestamp()
        clock.begin()
        try:
            response = await self._guarded(deepcopy(request), left)
        except BaseException as error:
            clock.finish(platform_failure=isinstance(error, RetryableProviderError))
            if isinstance(error, RetryableProviderError):
                self.runtime.budget.suspend()
            self._log(
                request, AttemptRecord(request, None, clock.raw() - started, ts, error)
            )
            raise
        clock.finish(platform_failure=False)
        self._log(request, AttemptRecord(request, response, clock.raw() - started, ts))
        return response

    async def _guarded(
        self, request: ProviderRequest, remaining_ms: int
    ) -> ProviderResponse:
        return await await_player_deadline(
            lambda: self.bindings.provider.complete(request), remaining_ms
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

    def _log(self, request: ProviderRequest, record: AttemptRecord) -> None:
        if record.request is not request:
            raise RuntimeError("审计请求错配")
        self.bindings.audit.append(self.runtime.turn_id, record)
