"""agents 层 google-genai 3.6 GenerateContent 适配，原生签名按 Part 原样续聊。"""

from asyncio import CancelledError

import httpx2
from google import genai
from google.genai import errors, types
from pydantic import ValidationError

from pkddz.agents.agent_types import (
    ProviderRequest,
    ProviderResponse,
    RetryableProviderError,
    ToolInvocation,
)
from pkddz.agents.gateway_usage import gateway_usage
from pkddz.agents.schema_export import export_gemini_tools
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
from pkddz.agents.sdk_usage import gemini_usage
from pkddz.store import JsonObject


class GeminiProvider:
    """每实例唯一模型/局/席；不使用 SDK chat 或自动执行工具的会话对象。"""

    @staticmethod
    def preflight(config: SDKConfig) -> SDKConfig:
        """资源和推理参数齐备前不构造 SDK 或 HTTP client。"""
        require_play_profile(config)
        session = SDKSession(config, export_gemini_tools())
        _params(session.config.params)
        return session.config

    def __init__(self, config: SDKConfig, http: SDKHTTP) -> None:
        """显式 Developer API 路径；借出的 HTTP client 仍属调用方。"""
        require_play_profile(config)
        self.session = SDKSession(config, export_gemini_tools())
        _params(self.session.config.params)
        self.http = http
        http.capture.claim(self)
        http.protect(
            SDKTarget(
                "generativelanguage.googleapis.com",
                f"/v1beta/models/{self.session.config.identity.model_id.removeprefix('models/')}:generateContent",
                (("x-goog-api-key", self.session.key),),
            ),
            self.session.key,
        )
        options = types.HttpOptions(
            base_url="https://generativelanguage.googleapis.com",
            api_version="v1beta",
            httpx_async_client=http.client,
            retry_options=types.HttpRetryOptions(attempts=1),
        )
        self.client = genai.Client(
            vertexai=False, api_key=self.session.key, http_options=options
        )

    async def complete(self, request: ProviderRequest) -> ProviderResponse:
        """一次 SDK 尝试只允许一次 HTTP，包括关闭默认自动续生成。"""
        self.session.begin(request)
        self.http.capture.response = {}
        self.http.capture.is_invalid = False
        self.http.guard.reset()
        try:
            await self.http.guard.cancellation.checkpoint()
            raw = await self._request(request)
            await self.http.guard.cancellation.checkpoint()
            response, blocks = self._response(request, raw)
            return self.session.finish(request, response, blocks)
        finally:
            self.http.guard.finish()
            self.session.is_busy = False

    async def _request(self, request: ProviderRequest) -> JsonObject:
        system, history = block_messages(self.session, request.messages, gemini=True)
        thinking, maximum = _params(request.params)
        config = types.GenerateContentConfig(
            system_instruction=system,
            tools=[types.Tool.model_validate(tool) for tool in request.tools],
            thinking_config=thinking,
            max_output_tokens=maximum,
            candidate_count=1,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(
                disable=True
            ),
            automatic_continuation=False,
            http_options=types.HttpOptions(
                retry_options=types.HttpRetryOptions(attempts=1)
            ),
        )
        contents = [types.Content.model_validate(message) for message in history]
        error: SDKError | RetryableProviderError | CancelledError
        try:
            response = await self.client.aio.models.generate_content(
                model=request.model_id, contents=contents, config=config
            )
            return self.http.capture.output_model(response, by_alias=True)
        except UnsafeSDKResponseError:
            return self.http.capture.invalid()
        except errors.APIError as caught:
            error = status_error(caught.code)
        except (httpx2.TransportError, RuntimeError):
            error = self.http.network_failure()
        except (ValueError, ValidationError, AttributeError, TypeError):
            return self.http.capture.invalid()
        await self.http.guard.cancellation.checkpoint()
        raise error

    def _response(
        self, request: ProviderRequest, raw: JsonObject
    ) -> tuple[ProviderResponse, list[JsonObject]]:
        try:
            self.session.require_safe(raw)
            candidates = objects(raw.get("candidates"))
            if len(candidates) != 1 or raw.get("promptFeedback"):
                raise ValueError("响应拒绝或无唯一候选")
            candidate = candidates[0]
            if candidate.get("finishReason") != "STOP":
                raise ValueError("响应过滤、截断或需要另一次续生成")
            content = finite_object(candidate.get("content"))
            if content.get("role") != "model":
                raise ValueError("无效原生角色")
            blocks = objects(content.get("parts"))
            text = "".join(_text(block) for block in blocks)
            calls = self._calls(request, blocks)
            usage = None
            if self.session.config.gateway is not None:
                usage = gateway_usage("generateContent", self.http.capture.response)
            else:
                usage = gemini_usage(self.http.capture.response)
            if usage is None:
                return self.session.invalid(raw), []
            response = ProviderResponse(text, calls, usage, self.session.raw(raw))
            return response, blocks
        except (ValueError, TypeError):
            return self.session.invalid(raw), []

    def _calls(
        self, request: ProviderRequest, blocks: list[JsonObject]
    ) -> tuple[ToolInvocation, ...]:
        return tuple(
            self._call(request, index, block)
            for index, block in enumerate(blocks)
            if "functionCall" in block
        )

    def _call(
        self, request: ProviderRequest, index: int, block: JsonObject
    ) -> ToolInvocation:
        function = finite_object(block["functionCall"])
        if function.get("partialArgs") or function.get("willContinue"):
            raise ValueError("不完整工具调用")
        native_id = function.get("id")
        identifier = f"gemini-{request.attempt_id}-{index}"
        if native_id is not None:
            identifier = required_text(native_id)
            native_id = identifier
        if (
            identifier in self.session.native_ids
            and self.session.native_ids[identifier] != native_id
        ):
            raise ValueError("原生 ID 与本地关联 ID 冲突")
        # Gemini id 是官方可选字段；只创建本地关联 ID，不篡改签名 Part。
        self.session.native_ids[identifier] = native_id
        block["_adapter_call_id"] = identifier
        identifier, name = tool_call(
            {"id": identifier, "name": function.get("name")}, self._names()
        )
        return ToolInvocation(identifier, name, finite_object(function.get("args")))

    def _names(self) -> frozenset[str]:
        declarations = objects(self.session.tools[0]["functionDeclarations"])
        return frozenset(str(tool["name"]) for tool in declarations)

    async def aclose(self) -> None:
        """关闭官方池与自建 client；inner transport 遵守显式所有权。"""
        if self.session.is_busy:
            raise SDKError("请先取消并等待在途请求结束")
        self.session.is_closed = True
        await self.client.aio.aclose()
        self.client.close()
        await self.http.aclose()


def _text(block: JsonObject) -> str:
    supported = {"text", "thought", "thoughtSignature", "functionCall", "partMetadata"}
    if set(block) - supported or len({"text", "functionCall"} & set(block)) != 1:
        raise ValueError("不支持的原生 Part")
    text = block.get("text", "")
    if not isinstance(text, str):
        raise ValueError("无效文本 Part")
    if block.get("thought"):
        return ""
    return text


def _params(params: JsonObject) -> tuple[types.ThinkingConfig, int]:
    if set(params) != {"thinking_config", "max_output_tokens"}:
        raise ValueError("必须显式选择 thinking_config 和 max_output_tokens")
    thinking = finite_object(params["thinking_config"])
    if not thinking or set(thinking) - {
        "thinking_budget",
        "thinking_level",
        "include_thoughts",
    }:
        raise ValueError("推理配置为空或含未知字段")
    choices = {"thinking_budget", "thinking_level"} & set(thinking)
    if len(choices) != 1 or thinking[next(iter(choices))] is None:
        raise ValueError("必须明确选择一个推理预算或档位")
    _validate_thinking(thinking)
    return types.ThinkingConfig.model_validate(thinking), positive_int(
        params["max_output_tokens"]
    )


def _validate_thinking(thinking: JsonObject) -> None:
    budget = thinking.get("thinking_budget", 0)
    if type(budget) is not int or budget < -1:
        raise ValueError("thinking_budget 必须为 -1 或非负整数")
    level = thinking.get("thinking_level", "LOW")
    if not isinstance(level, str) or level.upper() not in (
        "MINIMAL",
        "LOW",
        "MEDIUM",
        "HIGH",
    ):
        raise ValueError("thinking_level 必须为明确的官方档位")
    if (
        "include_thoughts" in thinking
        and type(thinking["include_thoughts"]) is not bool
    ):
        raise ValueError("include_thoughts 必须为布尔值")


def create_gemini_provider(config: SDKConfig) -> GeminiProvider:
    """真实入口先验证资源再创建 SDK；SDK 显式使用受控凭证。"""
    checked = GeminiProvider.preflight(config)
    return GeminiProvider(checked, SDKHTTP.live())
