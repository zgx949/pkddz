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
_ENTRY_FIELDS = [
    "id",
    "seq",
    "phase",
    "kind",
    "turn_id",
    "seat",
    "physical_seat",
    "engine_seat",
    "decision_id",
    "agent_id",
    "model_id",
    "ts",
    "latency_ms",
    "input_tokens",
    "output_tokens",
    "cost_usd",
    "error",
    "response",
    "request",
]
_ENUMS = {
    "phase": ("bid", "play"),
    "kind": ("call", "BidRequestStarted", "BidToolCalled"),
    "status": (
        "CREATED",
        "DEALT",
        "ACTIVE",
        "SUSPENDED",
        "LOCKED",
        "PLAYING",
        "FINISHED",
        "FORFEITED",
        "STOPPED",
    ),
}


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
        "error": _error_value(call.error),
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


def _error_value(value: str | None) -> JsonValue:
    if isinstance(value, str):
        value = value.removeprefix("UNACCOUNTED_USAGE; ")
    return parsed(value)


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
    """完整发现原始凭据后，按固定契约投影并统一脱敏所有内容。"""
    entry = {**entry, "ts": _timestamp(entry.get("ts"))}
    # 原始正文先过发现边界，再允许展开工具/消息；失败仍保持固定公共契约。
    if not isinstance(redact_dialogue(entry, secrets), dict):
        return _hidden_entry(entry, secrets)
    value = _contract(_entry_view(entry), secrets, entry)
    if value is None:
        value = _hidden_entry(entry, secrets)
    else:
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


def present_games(value: JsonObject, secrets: tuple[str, ...]) -> JsonObject:
    """摘要同样按固定位置重建字段，只将内容交给通用脱敏器。"""
    result = _contract(value, secrets)
    if result is None:
        return {"games": []}
    return result


def _entry_view(entry: JsonObject) -> JsonObject:
    result = {key: entry[key] for key in _ENTRY_FIELDS if key in entry}
    result["request"] = request_view(entry.get("request"))
    result["response"] = response_view(entry.get("response"))
    return result


def _fixed(key: str, value: JsonValue) -> bool:
    return isinstance(value, str) and value in _ENUMS.get(key, ())


def _pack(value: JsonObject) -> list[JsonValue]:
    return [{key: _pack_field(key, item)} for key, item in value.items()]


def _pack_field(key: str, value: JsonValue) -> JsonValue:
    if _fixed(key, value):
        return None
    if key in ("request", "response") and isinstance(value, dict):
        return _pack(value)
    if key in ("games", "tool_calls") and isinstance(value, list):
        return [_pack(object_value(item)) for item in value]
    return value


def _contract(
    value: JsonObject, secrets: tuple[str, ...], source: JsonValue = None
) -> JsonObject | None:
    # 单字段记录保留原 section 预算，解码依赖位置而不依赖已脱敏的键名。
    packed = _pack(value)
    if source is not None:
        packed.append({"raw": source})
    clean = redact_dialogue(packed, secrets)
    if isinstance(clean, list):
        clean = clean[: len(value)]
    return _unpack(value, clean)


def _unpack(template: JsonObject, packed: JsonValue) -> JsonObject | None:
    if not isinstance(packed, list) or len(packed) != len(template):
        return None
    if not all(isinstance(item, dict) and len(item) == 1 for item in packed):
        return None
    result: JsonObject = {}
    for (key, original), item in zip(template.items(), packed, strict=True):
        content = next(iter(object_value(item).values()))
        result[key] = _unpack_field(key, original, content)
    return result


def _unpack_field(key: str, original: JsonValue, content: JsonValue) -> JsonValue:
    if _fixed(key, original):
        return original
    if key in ("request", "response"):
        return _unpack_view(key, object_value(original), content)
    if key in ("games", "tool_calls"):
        return _unpack_items(original, content)
    return content


def _unpack_view(key: str, template: JsonObject, packed: JsonValue) -> JsonObject:
    result = {"request": request_view, "response": response_view}[key](_HIDDEN)
    if not isinstance(packed, list):
        return result
    for field, item in zip(template, packed, strict=False):
        if not isinstance(item, dict) or len(item) != 1:
            break
        result[field] = _unpack_field(field, template[field], next(iter(item.values())))
    return result


def _unpack_items(original: JsonValue, content: JsonValue) -> list[JsonValue]:
    if not isinstance(original, list) or not isinstance(content, list):
        return []
    result: list[JsonValue] = []
    for template, packed in zip(original, content, strict=False):
        item = _unpack(object_value(template), packed)
        if item is not None:
            result.append(item)
    return result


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
    clean = {
        key: _metadata_value(key, entry[key], secrets) for key in fields if key in entry
    }
    clean.update(agent_id=REDACTED, model_id=None)
    clean["request"] = request_view(_HIDDEN)
    clean["response"] = response_view(_HIDDEN)
    clean["error"] = None
    if entry.get("error") is not None:
        clean["error"] = {"summary": _HIDDEN, "details": _HIDDEN}
    return _metadata(clean)


def _metadata_value(key: str, value: JsonValue, secrets: tuple[str, ...]) -> JsonValue:
    if _fixed(key, value):
        return value
    return redact(value, secrets=secrets)


def _summary(error: JsonValue) -> str:
    if isinstance(error, str):
        error = parsed(error.removeprefix("UNACCOUNTED_USAGE; "))
    if isinstance(error, str):
        return error[:300]
    data = object_value(error)
    return str(data.get("message", data.get("type", "调用出错")))[:300]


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
