"""agents 层显式网关Responses叶适配；不替换官方ChatCompletions入口。"""

from pkddz.agents.agent_types import ProviderRequest, ProviderResponse, ToolInvocation
from pkddz.agents.gateway_http import gateway_session, protect, request
from pkddz.agents.gateway_usage import gateway_usage
from pkddz.agents.openai_agent import _params
from pkddz.agents.responses_messages import response_text, responses_messages
from pkddz.agents.sdk_config import SDKConfig
from pkddz.agents.sdk_http import SDKHTTP
from pkddz.agents.sdk_json import SDKError, arguments, objects
from pkddz.agents.sdk_messages import tool_call
from pkddz.store import JsonObject


class ResponsesProvider:
    """一次complete唯一HTTP，保留推理及function_call原生历史。"""

    @staticmethod
    def preflight(config: SDKConfig) -> SDKConfig:
        """HTTP构造前固定显式网关、协议、工具及推理输出上限。"""
        session = gateway_session(config, "responses")
        _params(session.config.params)
        return session.config

    def __init__(self, config: SDKConfig, http: SDKHTTP) -> None:
        """每局每席独立HTTP与原生会话，禁止默认host回落。"""
        checked = self.preflight(config)
        self.session = gateway_session(checked, "responses")
        self.http = http
        protect(self.session, http, self)

    async def complete(self, incoming: ProviderRequest) -> ProviderResponse:
        """保持原安全门、取消见证、响应捕获和未知usage停止边界。"""
        self.session.begin(incoming)
        self.http.capture.response = {}
        self.http.capture.is_invalid = False
        self.http.guard.reset()
        try:
            await self.http.guard.cancellation.checkpoint()
            raw = await self._request(incoming)
            await self.http.guard.cancellation.checkpoint()
            response, blocks = self._response(raw)
            return self.session.finish(incoming, response, blocks)
        finally:
            self.http.guard.finish()
            self.session.is_busy = False

    async def _request(self, incoming: ProviderRequest) -> JsonObject:
        system, inputs = responses_messages(self.session, incoming.messages)
        effort, maximum = _params(incoming.params)
        return await request(
            self.http,
            {
                "model": incoming.model_id,
                "instructions": system,
                "input": [*inputs],
                "tools": list(incoming.tools),
                "reasoning": {"effort": effort},
                "max_output_tokens": maximum,
                "store": False,
                "stream": False,
            },
        )

    def _response(self, raw: JsonObject) -> tuple[ProviderResponse, list[JsonObject]]:
        try:
            self.session.require_safe(raw)
            if raw.get("status") != "completed" or raw.get("error"):
                raise ValueError("Responses响应未完成")
            blocks = objects(raw.get("output"))
            if any(
                block.get("type") not in ("function_call", "reasoning", "message")
                for block in blocks
            ):
                raise ValueError("不支持的Responses输出")
            text = "".join(
                response_text(block)
                for block in blocks
                if block.get("type") == "message"
            )
            calls = tuple(
                self._call(block)
                for block in blocks
                if block.get("type") == "function_call"
            )
            usage = gateway_usage("responses", self.http.capture.response)
            return ProviderResponse(text, calls, usage, self.session.raw(raw)), blocks
        except (ValueError, TypeError):
            return self.session.invalid(raw), []

    def _call(self, block: JsonObject) -> ToolInvocation:
        known = frozenset(str(tool["name"]) for tool in self.session.tools)
        identifier, name = tool_call(
            {"id": block.get("call_id"), "name": block.get("name")}, known
        )
        return ToolInvocation(identifier, name, arguments(block.get("arguments")))

    async def aclose(self) -> None:
        """关闭前必须取消并排干在途任务，遵守inner transport所有权。"""
        if self.session.is_busy:
            raise SDKError("请先取消并等待在途请求结束")
        self.session.is_closed = True
        await self.http.aclose()
