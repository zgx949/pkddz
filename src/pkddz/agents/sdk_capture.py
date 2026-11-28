"""agents 层单个 HTTP 绑定的响应捕获，保留 SDK 未识别字段供安全审计。"""

import httpx2

from pkddz.agents.agent_messages import safe_json
from pkddz.agents.sdk_json import SDKError, arguments
from pkddz.agents.sdk_request_guard import SDKRequestGuard
from pkddz.store import JsonObject

_HTTP_OK = 200


class UnsafeSDKResponseError(SDKError):
    """原始成功响应若会被凭据策略改动，禁止 SDK 先解码/警告输出秘密。"""


class SDKCapture:
    """实例独占可变响应槽；不记录请求头，不输出日志或构造后台任务。"""

    def __init__(self, guard: SDKRequestGuard) -> None:
        """每个绑定独立，下一次 attempt 前清空。"""
        self.response: JsonObject = {}
        self.is_invalid = False
        self.owner: object | None = None
        self.key: str | None = None
        self.guard = guard

    def claim(self, owner: object) -> None:
        """一个响应槽只属于一个会话，不允许跨席共享绑定。"""
        if self.owner is not None:
            raise ValueError("HTTP 绑定已经属于另一个 SDK 会话")
        self.owner = owner

    async def receive(self, response: httpx2.Response) -> None:
        """提前读取响应体；解析失败仍以有限 JSON 文本保存原始输出。"""
        try:
            await response.aread()
        except httpx2.TransportError as error:
            self.guard.record_transport_error(error)
            raise
        self.is_invalid = False
        try:
            self.response = arguments(response.text)
        except (ValueError, TypeError):
            self.is_invalid = True
            self.response = {"unparsed_response": response.text}
        if response.status_code == _HTTP_OK and self.key is not None:
            self._require_safe()

    def _require_safe(self) -> None:
        secrets: tuple[str, ...] = ()
        if self.key is not None:
            secrets = (self.key,)
        if safe_json(self.response, secrets) != self.response:
            self.is_invalid = True
            raise UnsafeSDKResponseError("SDK 原始响应不满足安全审计凭据策略")

    def output(self, model: JsonObject) -> JsonObject:
        """SDK 模型仍用官方 JSON 序列化，附原始 JSON 防止未知字段丢失。"""
        if self.is_invalid:
            return self.invalid()
        return {**model, "_http_response": self.response}

    def invalid(self) -> JsonObject:
        """官方模型解析失败，不将捕获内容重新解释为可执行响应。"""
        return {"_sdk_invalid": True, "_http_response": self.response}
