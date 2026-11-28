"""agents 层单个 HTTP 绑定的响应捕获，保留 SDK 未识别字段供安全审计。"""

import httpx2

from pkddz.agents.sdk_json import arguments
from pkddz.store import JsonObject


class SDKCapture:
    """实例独占可变响应槽；不记录请求头，不输出日志或构造后台任务。"""

    def __init__(self) -> None:
        """每个绑定独立，下一次 attempt 前清空。"""
        self.response: JsonObject = {}
        self.is_invalid = False
        self.owner: object | None = None

    def claim(self, owner: object) -> None:
        """一个响应槽只属于一个会话，不允许跨席共享绑定。"""
        if self.owner is not None:
            raise ValueError("HTTP 绑定已经属于另一个 SDK 会话")
        self.owner = owner

    async def receive(self, response: httpx2.Response) -> None:
        """提前读取响应体；解析失败仍以有限 JSON 文本保存原始输出。"""
        await response.aread()
        self.is_invalid = False
        try:
            self.response = arguments(response.text)
        except (ValueError, TypeError):
            self.is_invalid = True
            self.response = {"unparsed_response": response.text}

    def output(self, model: JsonObject) -> JsonObject:
        """SDK 模型仍用官方 JSON 序列化，附原始 JSON 防止未知字段丢失。"""
        if self.is_invalid:
            return self.invalid()
        return {**model, "_http_response": self.response}

    def invalid(self) -> JsonObject:
        """官方模型解析失败，不将捕获内容重新解释为可执行响应。"""
        return {"_sdk_invalid": True, "_http_response": self.response}
