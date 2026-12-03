"""业务玩家历史与 PydanticAI 消息的轻量映射，原生签名只留在同席内存。"""

import json
from dataclasses import replace

from pydantic import BaseModel, TypeAdapter
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    SystemPromptPart,
    TextPart,
    ThinkingPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.tools import ToolDefinition

from pkddz.agents.audit.agent_cost import Usage
from pkddz.agents.audit.agent_messages import object_copy
from pkddz.agents.bidding.bid_models import EmptyBidArgs, SubmitBidArgs
from pkddz.agents.bidding.bid_schema import export_bid_openai_tools
from pkddz.agents.runtime.agent_types import (
    ModelCallError,
    ModelUsageError,
    ProviderResponse,
    ToolInvocation,
)
from pkddz.agents.tooling.schema_export import export_openai_tools
from pkddz.agents.tooling.tool_models import TOOL_DEFINITIONS
from pkddz.store import JsonObject

_JSON = TypeAdapter(JsonObject)
_RESPONSE = TypeAdapter(ModelResponse)
_PLAY_ARGS: dict[str, type[BaseModel]] = {
    tool.name: tool.parameters for tool in TOOL_DEFINITIONS
}
_BID_ARGS: dict[str, type[BaseModel]] = {
    "get_bid_rules": EmptyBidArgs,
    "get_bid_observation": EmptyBidArgs,
    "submit_bid": SubmitBidArgs,
}


def definitions(profile: str) -> list[ToolDefinition]:
    """同一冻结业务 schema 交 PydanticAI 包装所有供应商的原生工具。"""
    tools = export_openai_tools()
    if profile == "bid-v1":
        tools = export_bid_openai_tools()
    return [_definition(tool) for tool in tools]


def _definition(tool: JsonObject) -> ToolDefinition:
    function = object_copy(tool["function"])
    return ToolDefinition(
        name=str(function["name"]),
        description=str(function["description"]),
        parameters_json_schema=object_copy(function["parameters"]),
        strict=False,
    )


def history(
    messages: tuple[JsonObject, ...], native: dict[int, ModelResponse]
) -> list[ModelMessage]:
    """每次从最新本人历史构造，公开摘要过期及未执行工具裁剪立即生效。"""
    return [
        _message(message, native.get(index)) for index, message in enumerate(messages)
    ]


def _message(message: JsonObject, native: ModelResponse | None) -> ModelMessage:
    role = message.get("role")
    if role == "assistant":
        return _assistant(message, native)
    if role == "system":
        return ModelRequest(parts=[SystemPromptPart(str(message["content"]))])
    if role == "tool":
        return ModelRequest(
            parts=[
                ToolReturnPart(
                    str(message["name"]),
                    message["result"],
                    str(message["tool_call_id"]),
                )
            ]
        )
    content = message.get("content", "")
    if "observation" in message:
        content = json.dumps(message["observation"], ensure_ascii=False)
    return ModelRequest(parts=[UserPromptPart(str(content))])


def _assistant(message: JsonObject, native: ModelResponse | None) -> ModelResponse:
    calls = message.get("tool_calls", [])
    if not isinstance(calls, list):
        raise ValueError("助手工具调用必须为列表")
    normalized = [_tool_part(object_copy(call)) for call in calls]
    if native is not None:
        ids = {part.tool_call_id for part in normalized}
        parts = [part for part in native.parts if _retained(part, ids)]
        return replace(native, parts=parts)
    return ModelResponse(parts=[TextPart(str(message.get("content", ""))), *normalized])


def _tool_part(call: JsonObject) -> ToolCallPart:
    return ToolCallPart(
        str(call["name"]), object_copy(call["arguments"]), str(call["id"])
    )


def _retained(part: object, ids: set[str]) -> bool:
    return not isinstance(part, ToolCallPart) or part.tool_call_id in ids


def normalized(
    response: ModelResponse, profile: str, *, allow_missing_usage: bool = False
) -> ProviderResponse:
    """保存 PydanticAI 原生 thinking/signature/provider_details 和缓存 usage。"""
    tokens = _tokens(response, allow_missing_usage=allow_missing_usage)
    calls = _calls(response, profile, tokens)
    text = "".join(
        part.content for part in response.parts if isinstance(part, TextPart)
    )
    if not calls and not text.strip():
        raise ModelCallError(
            "供应商响应格式错误：未返回工具调用或有效文本", usage=tokens
        )
    raw = _raw(response)
    return ProviderResponse(text, calls, tokens, raw)


def _tokens(response: ModelResponse, *, allow_missing_usage: bool) -> Usage | None:
    usage = response.usage
    missing = (
        usage.unmeasured_requests
        or (
            not usage.has_values()
            and (response.metadata or {}).get("pkddz_usage_complete") is not True
        )
        or any(
            type(value) is not int
            for value in (usage.input_tokens, usage.output_tokens)
        )
    )
    if missing:
        if allow_missing_usage:
            return None
        raise ModelUsageError("供应商响应格式错误：缺少实际 usage")
    return Usage(
        usage.input_tokens,
        usage.output_tokens,
        usage.details.get("prompt_cache_hit_tokens", usage.cache_read_tokens),
    )


def _calls(
    response: ModelResponse, profile: str, usage: Usage | None
) -> tuple[ToolInvocation, ...]:
    try:
        return tuple(
            _invocation(part, profile)
            for part in response.parts
            if isinstance(part, ToolCallPart)
        )
    except (ValueError, TypeError, KeyError) as error:
        raise ModelCallError(f"供应商工具格式错误：{error}", usage=usage) from None


def _raw(response: ModelResponse) -> JsonObject:
    raw = _JSON.validate_json(
        _RESPONSE.dump_json(response, exclude_none=True, exclude_defaults=True)
    )
    thoughts = [
        part.content
        for part in response.parts
        if isinstance(part, ThinkingPart) and part.content
    ]
    if thoughts:
        raw["thinking"] = "\n".join(thoughts)
    return raw


def _invocation(part: ToolCallPart, profile: str) -> ToolInvocation:
    value = part.args
    if value is None:
        value = {}
    if isinstance(value, str):
        value = json.loads(value)
    arguments = _JSON.validate_python(value, strict=True)
    json.dumps(arguments, allow_nan=False)
    _validate(part.tool_name, arguments, profile)
    return ToolInvocation(part.tool_call_id, part.tool_name, arguments)


def _validate(name: str, arguments: JsonObject, profile: str) -> None:
    models = _PLAY_ARGS
    if profile == "bid-v1":
        models = _BID_ARGS
    schema = models.get(name)
    if schema is None:
        raise ValueError("工具名不在允许列表")
    data = arguments
    # 这里只验证参数形状；真实回合与请求身份仍由原窄边界注入。
    if name == "submit_action":
        data = {**arguments, "turn_id": 1, "request_id": "model-validation"}
    if name == "submit_bid":
        data = {**arguments, "decision_id": 1, "request_id": "model-validation"}
    schema.model_validate(data)
