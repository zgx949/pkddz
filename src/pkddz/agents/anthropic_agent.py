"""agents 层 Anthropic 2.14 Messages 适配；原生 thinking/signature 实例内保留。"""

from asyncio import CancelledError
from typing import cast

import anthropic
from anthropic._constants import ANTHROPIC_API_VERSION
from anthropic.types import MessageParam, ThinkingConfigParam, ToolParam
from pydantic import TypeAdapter

from pkddz.agents.agent_types import (
    ProviderRequest,
    ProviderResponse,
    RetryableProviderError,
    ToolInvocation,
)
from pkddz.agents.gateway_usage import gateway_usage
from pkddz.agents.schema_export import export_anthropic_tools
from pkddz.agents.sdk_capture import UnsafeSDKResponseError
from pkddz.agents.sdk_config import SDKConfig, positive_int
from pkddz.agents.sdk_http import SDKHTTP
from pkddz.agents.sdk_json import (
    SDKError,
    finite_object,
    objects,
    required_text,
    status_error,
)
from pkddz.agents.sdk_messages import block_messages, tool_call
from pkddz.agents.sdk_profiles import require_play_profile
from pkddz.agents.sdk_request_guard import SDKTarget
from pkddz.agents.sdk_session import SDKSession
from pkddz.agents.sdk_usage import anthropic_usage
from pkddz.store import JsonObject

_MIN_THINKING = 1024


class AnthropicProvider:
    """固定会话的官方异步客户端；每次 complete 只发送一个 Messages 请求。"""

    @staticmethod
    def preflight(config: SDKConfig) -> SDKConfig:
        """验证全部资源、凭证和推理参数，不创建 HTTP/SDK client。"""
        require_play_profile(config)
        session = SDKSession(config, export_anthropic_tools())
        _params(session.config.params)
        return session.config

    def __init__(self, config: SDKConfig, http: SDKHTTP) -> None:
        """HTTP 绑定 owned=False 时客户端由调用方负责关闭。"""
        require_play_profile(config)
        self.session = SDKSession(config, export_anthropic_tools())
        _params(self.session.config.params)
        self.http = http
        http.capture.claim(self)
        http.protect(
            SDKTarget(
                "api.anthropic.com",
                "/v1/messages",
                (
                    ("x-api-key", self.session.key),
                    ("anthropic-version", ANTHROPIC_API_VERSION),
                ),
            ),
            self.session.key,
        )
        self.client = anthropic.AsyncAnthropic(
            api_key=self.session.key,
            webhook_key="",
            base_url="https://api.anthropic.com",
            max_retries=0,
            http_client=http.client,
        )

    async def complete(self, request: ProviderRequest) -> ProviderResponse:
        """保留完整响应及 signed blocks；坏输出不会进入工具执行。"""
        self.session.begin(request)
        self.http.capture.response = {}
        self.http.capture.is_invalid = False
        self.http.guard.reset()
        try:
            await self.http.guard.cancellation.checkpoint()
            raw = await self._request(request)
            await self.http.guard.cancellation.checkpoint()
            response = self._response(raw)
            blocks = []
            if response.usage is not None:
                blocks = objects(raw.get("content", []))
            return self.session.finish(request, response, blocks)
        finally:
            self.http.guard.finish()
            self.session.is_busy = False

    async def _request(self, request: ProviderRequest) -> JsonObject:
        system, history = block_messages(self.session, request.messages, gemini=False)
        # SDK TypedDict 的 Iterable 字段不交给 Pydantic 惰性迭代器；此处
        # 只消费已严格构造的消息和精确匹配 T18 的声明，由 SDK 原生序列化。
        messages = cast(list[MessageParam], history)
        tools = cast(list[ToolParam], list(request.tools))
        thinking, maximum = _params(request.params)
        error: SDKError | RetryableProviderError | CancelledError
        try:
            response = await self.client.messages.create(
                model=request.model_id,
                system=system,
                messages=messages,
                tools=tools,
                thinking=thinking,
                max_tokens=maximum,
                stream=False,
            )
            return self.http.capture.output_model(response)
        except UnsafeSDKResponseError:
            return self.http.capture.invalid()
        except (anthropic.APIConnectionError, RuntimeError):
            if self.http.capture.is_invalid:
                return self.http.capture.invalid()
            error = self.http.network_failure()
        except anthropic.APIStatusError as caught:
            error = status_error(caught.status_code, anthropic=True)
        except (
            anthropic.APIResponseValidationError,
            ValueError,
            AttributeError,
            TypeError,
        ):
            return self.http.capture.invalid()
        await self.http.guard.cancellation.checkpoint()
        raise error

    def _response(self, raw: JsonObject) -> ProviderResponse:
        try:
            self.session.require_safe(raw)
            if (
                raw.get("stop_reason") not in ("end_turn", "tool_use")
                or raw.get("role") != "assistant"
            ):
                raise ValueError("响应拒绝或截断")
            blocks = objects(raw.get("content"))
            text = "".join(_text(block) for block in blocks)
            calls = tuple(
                self._call(block) for block in blocks if block.get("type") == "tool_use"
            )
            if bool(calls) != (raw.get("stop_reason") == "tool_use"):
                raise ValueError("工具与终止原因不匹配")
            usage = None
            if self.session.config.gateway is not None:
                usage = gateway_usage("messages", self.http.capture.response)
            else:
                usage = anthropic_usage(self.http.capture.response)
            if usage is None:
                return self.session.invalid(raw)
            return ProviderResponse(text, calls, usage, self.session.raw(raw))
        except (ValueError, TypeError):
            return self.session.invalid(raw)

    def _call(self, block: JsonObject) -> ToolInvocation:
        known = frozenset(str(tool["name"]) for tool in self.session.tools)
        identifier, name = tool_call(block, known)
        return ToolInvocation(identifier, name, finite_object(block.get("input")))

    async def aclose(self) -> None:
        """取消并 await 在途请求后关闭 client；不关闭借用的 inner transport。"""
        if self.session.is_busy:
            raise SDKError("请先取消并等待在途请求结束")
        self.session.is_closed = True
        await self.http.aclose()


def _text(block: JsonObject) -> str:
    kind = block.get("type")
    if kind == "text":
        value = block.get("text")
        if not isinstance(value, str):
            raise ValueError("无效文本内容块")
        return value
    if kind == "thinking":
        required_text(block.get("signature"))
    elif kind == "redacted_thinking":
        required_text(block.get("data"))
    elif kind != "tool_use":
        raise ValueError("不支持的原生内容块")
    return ""


def _params(params: JsonObject) -> tuple[ThinkingConfigParam, int]:
    if set(params) != {"thinking", "max_output_tokens"}:
        raise ValueError("必须显式选择 thinking 和 max_output_tokens")
    thinking = finite_object(params["thinking"])
    kind = thinking.get("type")
    expected = {"type"}
    if kind == "enabled":
        expected.add("budget_tokens")
        if positive_int(thinking.get("budget_tokens")) < _MIN_THINKING:
            raise ValueError("thinking budget 小于官方下限")
    if kind not in ("enabled", "disabled", "adaptive") or set(thinking) != expected:
        raise ValueError("需要明确有效的 thinking 配置")
    maximum = positive_int(params["max_output_tokens"])
    if kind == "enabled" and maximum <= positive_int(thinking["budget_tokens"]):
        raise ValueError("输出上限必须大于 thinking budget")
    return TypeAdapter(ThinkingConfigParam).validate_python(thinking), maximum


def create_anthropic_provider(config: SDKConfig) -> AnthropicProvider:
    """真实入口先校验全部资源，再构造会联网的客户端；不代表全局硬控费。"""
    checked = AnthropicProvider.preflight(config)
    return AnthropicProvider(checked, SDKHTTP.live())
