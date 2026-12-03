"""PydanticAI 单次模型调用；业务工具执行、重试与审计仍由 BaseAgent 负责。"""

import asyncio
from decimal import Decimal

import httpx2 as httpx
from anthropic import APIConnectionError as AnthropicConnectionError
from openai import APIConnectionError as OpenAIConnectionError
from pydantic_ai.exceptions import (
    ModelConnectionError,
    ModelHTTPError,
    ModelTimeoutError,
    UnexpectedModelBehavior,
)
from pydantic_ai.messages import ModelMessage, ModelResponse
from pydantic_ai.models import Model, ModelRequestParameters
from pydantic_ai.settings import ModelSettings

from pkddz.agents.audit.agent_cost import Unpriced, add_cost
from pkddz.agents.audit.agent_messages import TOOL_REMINDER, model_object
from pkddz.agents.llm import pydantic_messages, pydantic_models
from pkddz.agents.llm.gateway_tools import protocol_tools
from pkddz.agents.llm.pydantic_errors import diagnostic, model_error, network_error
from pkddz.agents.llm.sdk_config import SDKConfig, credential, validate_config
from pkddz.agents.runtime.agent_types import (
    ModelCallError,
    ProviderAdmissionError,
    ProviderRequest,
    ProviderResponse,
)
from pkddz.store import JsonObject


class PydanticProvider:
    """每局每席独立客户端和原生响应；不读取任何默认环境 Key 或代理。"""

    def __init__(
        self,
        config: SDKConfig,
        protocol: str,
        client: httpx.AsyncClient,
        *,
        model: Model | None = None,
    ) -> None:
        """可信装配预先校验 config，测试可注入 PydanticAI Test/FunctionModel。"""
        self.config = validate_config(config)
        self.protocol, self.client = protocol, client
        self.model = model
        if self.model is None:
            self.model = pydantic_models.create_model(self.config, protocol, client)
        self.native: dict[int, ModelResponse] = {}
        self.tools = tuple(protocol_tools(protocol, config.tool_profile))
        self.attempts, self.cost = 0, Decimal(0)
        self.busy = False

    async def complete(self, request: ProviderRequest) -> ProviderResponse:
        """一次尝试最多发送一个原生请求；离开原 except 再抛脱敏异常。"""
        self._admit(request)
        self.busy = True
        self.attempts += 1
        try:
            return await self._attempt(request)
        finally:
            self.busy = False

    async def _attempt(self, request: ProviderRequest) -> ProviderResponse:
        failure: Exception | None = None
        try:
            return await self._complete(request)
        except ModelCallError as error:
            failure = type(error)(
                diagnostic(str(error), (credential(self.config),)), usage=error.usage
            )
        except (
            ModelHTTPError,
            UnexpectedModelBehavior,
            ValueError,
            TypeError,
            KeyError,
        ) as error:
            failure = model_error(error, (credential(self.config),))
        except (
            httpx.HTTPError,
            TimeoutError,
            ConnectionError,
            ModelConnectionError,
            ModelTimeoutError,
            OpenAIConnectionError,
            AnthropicConnectionError,
        ) as error:
            failure = network_error(error, (credential(self.config),))
        if failure is None:
            raise RuntimeError("模型调用缺少结果")
        _checkpoint(str(failure))
        raise failure

    async def _complete(self, request: ProviderRequest) -> ProviderResponse:
        _checkpoint()
        parameters = ModelRequestParameters(
            function_tools=pydantic_messages.definitions(self.config.tool_profile)
        )
        messages = pydantic_messages.history(request.messages, self.native)
        settings = pydantic_models.model_settings(self.config, self.protocol)
        if self.model is None:
            raise RuntimeError("尚未构造模型")
        response = await self._response(messages, settings, parameters)
        _checkpoint()
        limited = self.config.budget_limit_enabled
        allow_missing_usage = (
            isinstance(self.config.price, Unpriced)
            and limited is not None
            and not limited()
        )
        result = pydantic_messages.normalized(
            response, self.config.tool_profile, allow_missing_usage=allow_missing_usage
        )
        if not result.calls and request.messages[-1].get("content") == TOOL_REMINDER:
            raise ModelCallError(
                "供应商响应格式错误或内容审核拒答：未返回工具调用", usage=result.usage
            )
        self.native[len(request.messages)] = response
        if result.usage is not None and not isinstance(self.config.price, Unpriced):
            self.cost = add_cost(self.cost, self.config.price.cost(result.usage))
        return result

    async def _response(
        self,
        messages: list[ModelMessage],
        settings: ModelSettings,
        parameters: ModelRequestParameters,
    ) -> ModelResponse:
        if self.model is None:
            raise RuntimeError("尚未构造模型")
        if self.protocol != "messages":
            return await self.model.request(messages, settings, parameters)
        async with self.model.request_stream(messages, settings, parameters) as stream:
            async for _event in stream:
                pass
            return stream.get()

    def _admit(self, request: ProviderRequest) -> None:
        limited = self.config.budget_limit_enabled
        enabled = limited is None or limited()
        if self.busy or self.client.is_closed:
            raise ProviderAdmissionError("会话已关闭或正在执行")
        if enabled and isinstance(self.config.price, Unpriced):
            raise ProviderAdmissionError("未定价选手不能在预算保护开启时调用")
        if self.attempts >= self.config.call_budget or (
            enabled and self.cost >= self.config.cost_cap_usd
        ):
            raise ProviderAdmissionError("会话调用或费用预算已耗尽")
        if (
            request.model_id != self.config.identity.model_id
            or request.params != self.config.params
        ):
            raise ProviderAdmissionError("请求模型或参数不匹配固定会话")
        if request.tools != self.tools:
            raise ProviderAdmissionError("请求工具不匹配固定会话")
        for message in request.messages:
            self._message_admission(message)

    def _message_admission(self, message: JsonObject) -> None:
        if model_object(message, (credential(self.config),)) != message:
            raise ProviderAdmissionError("请求包含未经隔离的私有字段或凭证")
        observation = message.get("observation")
        if not isinstance(observation, dict):
            return
        identity = self.config.identity
        if (observation.get("game_id"), observation.get("my_seat")) != (
            identity.game_id,
            int(identity.seat),
        ):
            raise ProviderAdmissionError("观测与固定局/座位不匹配")

    async def aclose(self) -> None:
        """拥有的客户端只在在途请求已结束后关闭，可重复调用。"""
        if self.busy:
            raise ProviderAdmissionError("请先取消并等待在途请求结束")
        if self.client.is_closed:
            await self.client._transport.aclose()
            return
        await self.client.aclose()


def create_provider(config: SDKConfig, protocol: str) -> PydanticProvider:
    """所有四家均走同一个 PydanticAI 调用与资源路径。"""
    checked = validate_config(config)
    return PydanticProvider(checked, protocol, pydantic_models.create_http_client())


def create_gateway_provider(config: SDKConfig) -> PydanticProvider:
    """动态模型/BaseURL/Key 仅从当前局的可信快照注入。"""
    if config.gateway is None:
        raise ValueError("必须显式配置网关")
    return create_provider(config, config.gateway.protocol)


def create_deepseek_provider(config: SDKConfig) -> PydanticProvider:
    """DeepSeek 使用原生 OpenAIChatModel，支持 bid/play 工具。"""
    return create_provider(config, "chat_completions")


def _checkpoint(detail: str | None = None) -> None:
    """SDK 或底层吞取消后仍拒绝迟到响应，不执行已停止回合的动作。"""
    task = asyncio.current_task()
    if task is not None and task.cancelling():
        error = asyncio.CancelledError("模型请求已取消，拒绝迟到响应")
        if detail is not None:
            error.add_note(detail)
        raise error
