"""agents 层 OpenAI 3.60 Chat Completions 适配；导入本叶需 llm extra。"""

import json
from asyncio import CancelledError
from typing import Literal

import openai
from openai.types.chat import ChatCompletionMessageParam, ChatCompletionToolUnionParam
from pydantic import TypeAdapter

from pkddz.agents.agent_types import (
    ProviderRequest,
    ProviderResponse,
    RetryableProviderError,
    ToolInvocation,
)
from pkddz.agents.schema_export import export_openai_tools
from pkddz.agents.sdk_capture import UnsafeSDKResponseError
from pkddz.agents.sdk_config import SDKConfig, positive_int
from pkddz.agents.sdk_http import SDKHTTP
from pkddz.agents.sdk_json import (
    SDKError,
    arguments,
    finite_object,
    objects,
    status_error,
)
from pkddz.agents.sdk_messages import openai_messages, tool_call
from pkddz.agents.sdk_request_guard import SDKTarget
from pkddz.agents.sdk_session import SDKSession
from pkddz.agents.sdk_usage import openai_usage
from pkddz.store import JsonObject

type _Effort = Literal["none", "minimal", "low", "medium", "high", "xhigh"]


class OpenAIProvider:
    """固定局/席/模型的单次官方调用；HTTP 绑定必须显式注入。

    先调用 preflight 再创建 SDKHTTP.live/offline，再构造本实例；构造也重复
    校验。SDKHTTP.owned=False 时借出的 inner transport 由调用方关闭。无后台重试。
    """

    @staticmethod
    def preflight(config: SDKConfig) -> SDKConfig:
        """验证资源/凭证和明确推理配置；失败时不创建客户端。"""
        session = SDKSession(config, export_openai_tools())
        _params(session.config.params)
        return session.config

    def __init__(self, config: SDKConfig, http: SDKHTTP) -> None:
        """只构造官方异步客户端，禁用 SDK 隐式重试及环境路由。"""
        self.session = SDKSession(config, export_openai_tools())
        _params(self.session.config.params)
        self.http = http
        http.capture.claim(self)
        http.protect(
            SDKTarget(
                "api.openai.com",
                "/v1/chat/completions",
                (("authorization", f"Bearer {self.session.key}"),),
            ),
            self.session.key,
        )
        self.client = openai.AsyncOpenAI(
            api_key=self.session.key,
            admin_api_key="",
            webhook_secret="",
            organization="",
            project="",
            base_url="https://api.openai.com/v1",
            max_retries=0,
            http_client=http.client,
        )

    async def complete(self, request: ProviderRequest) -> ProviderResponse:
        """执行一次 HTTP；平台错误可退款，坏响应在 T20 执行工具前停止。"""
        self.session.begin(request)
        self.http.capture.response = {}
        self.http.capture.is_invalid = False
        self.http.guard.reset()
        try:
            await self.http.guard.cancellation.checkpoint()
            raw = await self._request(request)
            await self.http.guard.cancellation.checkpoint()
            response = self._response(raw)
            return self.session.finish(request, response, [])
        finally:
            self.http.guard.finish()
            self.session.is_busy = False

    async def _request(self, request: ProviderRequest) -> JsonObject:
        messages, tools = _inputs(request)
        effort, maximum = _params(request.params)
        error: SDKError | RetryableProviderError | CancelledError
        try:
            response = await self.client.chat.completions.create(
                model=request.model_id,
                messages=messages,
                tools=tools,
                reasoning_effort=effort,
                max_completion_tokens=maximum,
                n=1,
                stream=False,
            )
            return self.http.capture.output(
                finite_object(
                    json.loads(
                        response.model_dump_json(exclude_none=True, warnings="error")
                    )
                )
            )
        except UnsafeSDKResponseError:
            return self.http.capture.invalid()
        except (openai.APIConnectionError, RuntimeError):
            if self.http.capture.is_invalid:
                return self.http.capture.invalid()
            error = self.http.network_failure()
        except openai.APIStatusError as caught:
            error = status_error(caught.status_code)
        except (
            openai.APIResponseValidationError,
            ValueError,
            AttributeError,
            TypeError,
        ):
            return self.http.capture.invalid()
        raise error

    def _response(self, raw: JsonObject) -> ProviderResponse:
        try:
            self.session.require_safe(raw)
            choices = objects(raw.get("choices"))
            if len(choices) != 1:
                raise ValueError("必须返回唯一候选")
            choice = choices[0]
            message = finite_object(choice.get("message"))
            if choice.get("finish_reason") not in ("stop", "tool_calls") or message.get(
                "refusal"
            ):
                raise ValueError("响应拒绝或截断")
            text = message.get("content")
            if text is None:
                text = ""
            if (
                not isinstance(text, str)
                or message.get("function_call")
                or message.get("audio")
            ):
                raise ValueError("响应不是文本/原生函数调用")
            calls = tuple(
                self._call(item) for item in objects(message.get("tool_calls", []))
            )
            if bool(calls) != (choice.get("finish_reason") == "tool_calls"):
                raise ValueError("工具与终止原因不匹配")
            usage = openai_usage(self.http.capture.response)
            if usage is None:
                return self.session.invalid(raw)
            return ProviderResponse(text, calls, usage, self.session.raw(raw))
        except (ValueError, TypeError):
            return self.session.invalid(raw)

    def _call(self, value: JsonObject) -> ToolInvocation:
        if value.get("type") != "function":
            raise ValueError("不支持非函数工具")
        function = finite_object(value.get("function"))
        known = frozenset(_tool_name(tool) for tool in self.session.tools)
        identifier, name = tool_call(
            {"id": value.get("id"), "name": function.get("name")}, known
        )
        return ToolInvocation(identifier, name, arguments(function.get("arguments")))

    async def aclose(self) -> None:
        """阻止新调用并关闭自建 client；借用的 inner transport 不关闭。"""
        if self.session.is_busy:
            raise SDKError("请先取消并等待在途请求结束")
        self.session.is_closed = True
        await self.http.aclose()


def _tool_name(tool: JsonObject) -> str:
    return str(finite_object(tool["function"])["name"])


def _inputs(
    request: ProviderRequest,
) -> tuple[list[ChatCompletionMessageParam], list[ChatCompletionToolUnionParam]]:
    messages = TypeAdapter(list[ChatCompletionMessageParam]).validate_python(
        openai_messages(request.messages)
    )
    tools = TypeAdapter(list[ChatCompletionToolUnionParam]).validate_python(
        list(request.tools)
    )
    return messages, tools


def _params(params: JsonObject) -> tuple[_Effort, int]:
    if set(params) != {"reasoning_effort", "max_output_tokens"}:
        raise ValueError("必须显式选择 reasoning_effort 和 max_output_tokens")
    if params["reasoning_effort"] not in (
        "none",
        "minimal",
        "low",
        "medium",
        "high",
        "xhigh",
    ):
        raise ValueError("reasoning_effort 不是官方支持的明确选择")
    effort = TypeAdapter(_Effort).validate_python(params["reasoning_effort"])
    return effort, positive_int(params["max_output_tokens"])


def create_openai_provider(config: SDKConfig) -> OpenAIProvider:
    """真实入口先校验全部资源，再构造会联网的客户端；不代表全局硬控费。"""
    checked = OpenAIProvider.preflight(config)
    return OpenAIProvider(checked, SDKHTTP.live())
