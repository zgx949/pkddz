"""Agent 审计的展示投影；独立于冻结引擎/WS wire schema。"""

import json
from datetime import UTC, datetime

from pydantic import JsonValue, TypeAdapter

from pkddz.store import (
    REDACTED,
    JsonObject,
    LlmCall,
    StoreError,
    redact,
    redact_dialogue,
    showmatch_audit,
)

_JSON = TypeAdapter(JsonValue)
_VIEW_LIMIT = 262144
_METADATA_LIMIT = 256
_HIDDEN = "对话超出安全深度或体积限制，正文已隐藏"


def object_value(value: JsonValue) -> JsonObject:
    """宽容供应商原始 JSON，非对象保留在 raw 视图。"""
    if isinstance(value, dict):
        return value
    return {}


def parsed(value: JsonValue) -> JsonValue:
    """只解析可读 JSON 字符串，普通正文原样保留。"""
    if isinstance(value, str):
        try:
            return _JSON.validate_json(value)
        except (ValueError, RecursionError):
            return value
    return value


def call_entry(call: LlmCall, identifier: int, seq: int, phase: str) -> JsonObject:
    """完整调用保留原始资料，未知费用/usage 用 null 表示。"""
    request = object_value(call.request)
    response = object_value(call.response)
    accounting = object_value(response.get("accounting"))
    entry: JsonObject = {
        "id": identifier,
        "seq": seq,
        "phase": phase,
        "kind": "call",
        "turn_id": call.turn_id,
        "seat": call.seat,
        "agent_id": call.agent_id,
        "model_id": request.get("model_id", request.get("model")),
        "ts": call.ts,
        "latency_ms": call.latency_ms,
        "input_tokens": call.input_tokens,
        "output_tokens": call.output_tokens,
        "cost_usd": call.cost_usd,
        "error": parsed(call.error),
        "request": call.request,
        "response": call.response,
    }
    if _unknown_usage(call, response, accounting):
        entry.update(input_tokens=None, output_tokens=None, cost_usd=None)
    if accounting.get("reason") == "unpriced_gateway":
        _unpriced_counts(entry, call, response)
    if phase == "bid":
        entry.update(physical_seat=call.seat, decision_id=call.turn_id)
    return entry


def _unpriced_counts(entry: JsonObject, call: LlmCall, response: JsonObject) -> None:
    entry.update(input_tokens=None, output_tokens=None, cost_usd=None)
    if not isinstance(response.get("usage"), dict):
        return
    # 与持久审计共用 canonical 校验；SQL 分配的 id 不是新审计输入的一部分。
    candidate = call.model_copy(update={"id": None})
    try:
        checked = showmatch_audit.validate_audit_call(candidate)
    except StoreError:
        return
    if checked == candidate:
        entry.update(input_tokens=call.input_tokens, output_tokens=call.output_tokens)


def _unknown_usage(call: LlmCall, response: JsonObject, accounting: JsonObject) -> bool:
    if accounting.get("complete") is not None:
        return accounting.get("complete") is False
    usage = object_value(response.get("usage"))
    complete = all(
        type(usage.get(key)) is int and int(str(usage[key])) >= 0
        for key in ("input_tokens", "output_tokens")
    )
    return "UNACCOUNTED_USAGE" in (call.error or "") and not complete


def present(entry: JsonObject, secrets: tuple[str, ...]) -> JsonObject:
    """先对全部原始字段一起脱敏，再提取气泡与工具参数，避免旁路泄露。"""
    entry = {**entry, "ts": _timestamp(entry.get("ts"))}
    value = redact_dialogue(entry, secrets)
    if not isinstance(value, dict):
        value = _hidden_entry(entry, secrets)
    else:
        value["request"] = request_view(value.get("request"))
        value["response"] = response_view(value.get("response"))
        error = value.get("error")
        if error is not None:
            value["error"] = {"summary": _summary(error), "details": error}
    clean = _metadata(value)
    if len(json.dumps(clean)) > _VIEW_LIMIT:
        request = object_value(clean.get("request"))
        request["raw"] = _HIDDEN
        clean["request"] = request
    if len(json.dumps(clean)) > _VIEW_LIMIT:
        clean["request"] = request_view(_HIDDEN)
    if len(json.dumps(clean)) > _VIEW_LIMIT:
        clean = _hidden_entry(entry, secrets)
    return clean


def _timestamp(value: JsonValue) -> str:
    try:
        return (
            datetime.fromisoformat(str(value))
            .astimezone(UTC)
            .isoformat(timespec="microseconds")
        )
    except (ValueError, OverflowError):
        return str(value)[:_METADATA_LIMIT]


def _metadata(entry: JsonObject) -> JsonObject:
    """正文保留独立预算；所有顶层元数据文本使用紧凑长度上限。"""
    clean = dict(entry)
    for key, value in entry.items():
        if key not in ("request", "response", "error") and isinstance(value, str):
            clean[key] = value[:_METADATA_LIMIT]
    return clean


def _hidden_entry(entry: JsonObject, secrets: tuple[str, ...]) -> JsonObject:
    """正文失败封闭仍保留固定元数据，使前端能展示截断条目而非轮询失败。"""
    fields = (
        "id",
        "seq",
        "phase",
        "kind",
        "turn_id",
        "seat",
        "ts",
        "latency_ms",
        "input_tokens",
        "output_tokens",
        "cost_usd",
        "engine_seat",
        "physical_seat",
        "decision_id",
    )
    clean = object_value(
        redact({key: entry[key] for key in fields if key in entry}, secrets=secrets)
    )
    clean.update(agent_id=REDACTED, model_id=None)
    clean["request"] = request_view(_HIDDEN)
    clean["response"] = response_view(_HIDDEN)
    clean["error"] = None
    if entry.get("error") is not None:
        clean["error"] = {"summary": _HIDDEN, "details": _HIDDEN}
    return _metadata(clean)


def _summary(error: JsonValue) -> str:
    if isinstance(error, str):
        return error[:240]
    data = object_value(error)
    return str(data.get("message", data.get("type", "调用出错")))[:240]


def request_view(raw: JsonValue) -> JsonObject:
    """展示原请求消息、system 和可用工具名。"""
    data = object_value(raw)
    messages = data.get("messages", [])
    if not isinstance(messages, list):
        messages = []
    tools = data.get("tools", [])
    if not isinstance(tools, list):
        tools = []
    return {
        "system": data.get("system"),
        "messages": messages,
        "prompt": data.get("prompt"),
        "tools": _tool_names(tools),
        "raw": raw,
    }


def _tool_name(tool: JsonValue) -> JsonValue:
    if isinstance(tool, str):
        return tool
    data = object_value(tool)
    name = data.get("name", object_value(data.get("function")).get("name"))
    if name is None:
        return "工具声明已隐藏"
    return name


def _tool_names(tools: list[JsonValue]) -> list[JsonValue]:
    names: list[JsonValue] = []
    for tool in tools:
        declarations = object_value(tool).get("functionDeclarations")
        if isinstance(declarations, list):
            names.extend(_declaration_names(declarations))
        else:
            names.append(_tool_name(tool))
    return names


def _declaration_names(declarations: list[JsonValue]) -> list[JsonValue]:
    return [_tool_name(item) for item in declarations]


def response_view(raw: JsonValue) -> JsonObject:
    """兼容原生与 OpenAI function 形状，参数 JSON 保持可读。"""
    data = object_value(raw)
    calls = data.get("tool_calls", [])
    if not isinstance(calls, list):
        calls = []
    return {
        "text": data.get("text", data.get("content")),
        "tool_calls": [_tool_call(call) for call in calls],
        "raw": raw,
    }


def _tool_call(call: JsonValue) -> JsonObject:
    data = object_value(call)
    function = object_value(data.get("function", data))
    return {
        "name": function.get("name"),
        "arguments": parsed(function.get("arguments", function.get("args"))),
    }
