"""agents 层 SDK 会话的固定身份、有限尝试和原生续聊映射。"""

from copy import deepcopy
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from pkddz.agents.agent_cost import Unpriced, add_cost
from pkddz.agents.agent_messages import model_object, safe_json
from pkddz.agents.agent_types import ProviderRequest, ProviderResponse, ToolInvocation
from pkddz.agents.sdk_config import SDKConfig, credential, validate_config
from pkddz.agents.sdk_json import (
    SDKError,
    dumps,
    finite_object,
    objects,
    required_text,
    sanitized,
)
from pkddz.store import JsonObject


@dataclass(frozen=True)
class NativeReply:
    """同一会话特定历史位置的标准输出及完整原生助手内容。"""

    normalized: JsonObject
    blocks: tuple[JsonObject, ...]


class SDKSession:
    """实例拥有独立可变续聊映射；不读取 T20 私有状态或共享局内数据。"""

    def __init__(self, config: SDKConfig, tools: list[JsonObject]) -> None:
        """资源预检先于凭证读取和客户端构造。"""
        self.config = validate_config(config)
        self.tools = deepcopy(tools)
        self._tools = deepcopy(tools)
        self._profile = self.config.tool_profile
        self.key = credential(self.config)
        self.replies: dict[int, NativeReply] = {}
        self.native_ids: dict[str, str | None] = {}
        self.attempts = 0
        self.cost = Decimal(0)
        self.is_closed = False
        self.is_busy = False
        self.is_incomplete = False

    def begin(self, request: ProviderRequest) -> None:
        """固定模型/参数/schema；预算保护开启时拒绝未知费用或耗尽。"""
        enabled = self.config.budget_limit_enabled
        limited = enabled is None or enabled()
        if limited and isinstance(self.config.price, Unpriced):
            raise SDKError("未定价选手不能在预算保护开启时调用")
        if self.is_closed or self.is_busy or (limited and self.is_incomplete):
            raise SDKError("会话已关闭、正在执行或费用不完整")
        if self.config.tool_profile != self._profile or self.tools != self._tools:
            raise SDKError("禁止切换固定 profile 或工具声明")
        if request.model_id != self.config.identity.model_id:
            raise SDKError("请求模型不匹配固定会话")
        if request.params != self.config.params or list(request.tools) != self._tools:
            raise SDKError("请求参数或工具不匹配固定配置")
        if self.attempts >= self.config.call_budget or (
            limited and self.cost >= self.config.cost_cap_usd
        ):
            raise SDKError("会话声明的调用或费用预算已耗尽")
        finite_object(request.params)
        self._observations(request)
        self.is_busy = True
        self.attempts += 1

    def _observations(self, request: ProviderRequest) -> None:
        for message in request.messages:
            if model_object(message, (self.key,)) != message:
                raise SDKError("请求包含未经隔离的私有字段或凭证")
            self._observation(message)

    def _observation(self, message: JsonObject) -> None:
        observation = message.get("observation")
        if observation is None:
            return
        data = finite_object(observation)
        identity = self.config.identity
        if (data.get("game_id"), data.get("my_seat")) != (
            identity.game_id,
            int(identity.seat),
        ):
            raise SDKError("观测与固定局/座位不匹配")

    def finish(
        self,
        request: ProviderRequest,
        response: ProviderResponse,
        blocks: list[JsonObject],
    ) -> ProviderResponse:
        """保存原生元数据；未知费用使会话 fail-closed，不再进行后续调用。"""
        if safe_json(list(blocks), (self.key,)) != blocks:
            response = self.invalid(response.raw)
            blocks = []
        self.is_incomplete = response.usage is None or isinstance(
            self.config.price, Unpriced
        )
        if response.usage is not None and not isinstance(self.config.price, Unpriced):
            self.cost = add_cost(self.cost, self.config.price.cost(response.usage))
        normalized: JsonObject = {
            "role": "assistant",
            "content": response.text,
            "tool_calls": [normalized_call(call) for call in response.calls],
        }
        self.replies[len(request.messages)] = NativeReply(
            model_object(normalized, (self.key,)), tuple(deepcopy(blocks))
        )
        return response

    def native(self, index: int, message: JsonObject) -> list[JsonObject]:
        """精确匹配本实例原输出；仅允许 T20 删除未执行的尾部调用。"""
        reply = self.replies.get(index)
        if reply is None:
            raise SDKError("缺少本会话原生续聊元数据")
        if safe_json(list(reply.blocks), (self.key,)) != list(reply.blocks):
            raise SDKError("原生续聊内容不满足安全审计凭据策略")
        expected = deepcopy(reply.normalized)
        original = objects(expected.get("tool_calls"))
        calls = objects(message.get("tool_calls", []))
        if calls != original[: len(calls)]:
            raise SDKError("历史工具调用与原生响应不匹配")
        expected["tool_calls"] = list(calls)
        if message != expected:
            raise SDKError("助手历史与本实例原生响应不匹配")
        return deepcopy(list(reply.blocks))

    def raw(self, value: JsonObject) -> JsonObject:
        """保留官方完整有限 JSON，经凭证脱敏后用于 T20 审计。"""
        return sanitized(value, self.key)

    def invalid(
        self, raw: JsonObject, *, reason: Literal["response", "refusal"] = "response"
    ) -> ProviderResponse:
        """坏响应保留审计但 usage 未知；T20 在工具执行和玩家判罚前停止。"""
        return ProviderResponse(
            raw={
                "sdk_response": self.raw(raw),
                "invalid_response": True,
                "failure_kind": reason,
            }
        )

    def require_safe(self, raw: JsonObject) -> None:
        """拒绝含凭证的模型输出，避免原生签名映射重注入秘密。"""
        if raw.get("_sdk_invalid") or self.raw(raw) != raw:
            raise ValueError("供应商输出包含凭证")


def normalized_call(call: ToolInvocation) -> JsonObject:
    """复制 T20 标准助手调用形状，不另定义工具字段。"""
    return {"id": call.call_id, "name": call.name, "arguments": call.arguments}


def message_text(message: JsonObject) -> str:
    """将 T20 完整玩家观测或普通文本编码为原生文本。"""
    if "observation" in message:
        return dumps(finite_object(message["observation"]))
    value = message.get("content")
    if not isinstance(value, str):
        raise SDKError("消息必须包含文本或完整玩家观测")
    return value


def match_results(message: JsonObject, pending: dict[str, str]) -> tuple[str, str]:
    """逐一消费待返回工具 ID；未知、重复或错名结果在网络前拒绝。"""
    identifier = required_text(message.get("tool_call_id"))
    name = required_text(message.get("name"))
    if not pending or identifier != next(iter(pending)):
        raise SDKError("工具结果必须按原生调用顺序返回")
    if pending.pop(identifier, None) != name:
        raise SDKError("工具结果关联 ID 或名称不匹配")
    return identifier, name


def add_calls(message: JsonObject, pending: dict[str, str]) -> None:
    """建立一轮唯一调用 ID 映射，结果全部配齐才允许后续消息。"""
    if pending:
        raise SDKError("前一轮工具结果尚未完整返回")
    for call in objects(message.get("tool_calls", [])):
        identifier = required_text(call.get("id"))
        if identifier in pending:
            raise SDKError("重复工具关联 ID")
        pending[identifier] = required_text(call.get("name"))
