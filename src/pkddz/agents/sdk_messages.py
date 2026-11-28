"""agents 层 T20 标准消息到三家原生协议的纯转换，不驱动比赛或工具。"""

from pkddz.agents.sdk_json import SDKError, dumps, finite_object, objects, required_text
from pkddz.agents.sdk_session import SDKSession, add_calls, match_results, message_text
from pkddz.store import JsonObject


def openai_messages(messages: tuple[JsonObject, ...]) -> list[JsonObject]:
    """Chat Completions 的嵌套函数请求及独立 tool 结果。"""
    pending: dict[str, str] = {}
    result = [_openai_message(message, pending) for message in messages]
    _complete(pending)
    return result


def _openai_message(message: JsonObject, pending: dict[str, str]) -> JsonObject:
    role = message.get("role")
    if role == "tool":
        identifier, _name = match_results(message, pending)
        return {
            "role": "tool",
            "tool_call_id": identifier,
            "content": dumps(message["result"]),
        }
    _complete(pending)
    if role in ("user", "system"):
        return {"role": role, "content": message_text(message)}
    if role != "assistant":
        raise SDKError("不支持的消息角色")
    add_calls(message, pending)
    result: JsonObject = {"role": "assistant", "content": message_text(message)}
    calls = objects(message.get("tool_calls", []))
    if calls:
        result["tool_calls"] = [_openai_call(call) for call in calls]
    return result


def _openai_call(call: JsonObject) -> JsonObject:
    return {
        "id": call["id"],
        "type": "function",
        "function": {"name": call["name"], "arguments": dumps(call["arguments"])},
    }


def block_messages(
    session: SDKSession, messages: tuple[JsonObject, ...], *, gemini: bool
) -> tuple[str, list[JsonObject]]:
    """Anthropic/Gemini 的有序内容块，工具结果按同轮合并。"""
    system: list[str] = []
    result: list[JsonObject] = []
    pending: dict[str, str] = {}
    for index, message in enumerate(messages):
        role = message.get("role")
        if role == "system":
            _complete(pending)
            system.append(message_text(message))
        else:
            block = _block_message(session, (index, message), pending, gemini=gemini)
            _append(result, block, gemini=gemini)
    _complete(pending)
    return "\n\n".join(system), result


def _block_message(
    session: SDKSession,
    indexed: tuple[int, JsonObject],
    pending: dict[str, str],
    *,
    gemini: bool,
) -> JsonObject:
    index, message = indexed
    if message.get("role") == "tool":
        identifier, name = match_results(message, pending)
        return _result_message(session, message, (identifier, name), gemini=gemini)
    _complete(pending)
    if message.get("role") == "user":
        return _content("user", [{"text": message_text(message)}], gemini=gemini)
    if message.get("role") != "assistant":
        raise SDKError("不支持的消息角色")
    blocks = session.native(index, message)
    add_calls(message, pending)
    if gemini:
        _require_gemini_reply(blocks, pending)
    blocks = [_native_block(block, pending, gemini=gemini) for block in blocks]
    return _content("assistant", [block for block in blocks if block], gemini=gemini)


def _require_gemini_reply(blocks: list[JsonObject], calls: dict[str, str]) -> None:
    original_count = sum("functionCall" in block for block in blocks)
    has_signature = any("thoughtSignature" in block for block in blocks)
    if original_count != len(calls) and has_signature:
        raise SDKError("T20 已裁剪带签名响应的工具组，无法忠实续聊")


def _native_block(
    block: JsonObject, calls: dict[str, str], *, gemini: bool
) -> JsonObject:
    if gemini:
        call = block.get("functionCall")
        identifier = block.pop("_adapter_call_id", None)
        if isinstance(call, dict) and identifier not in calls:
            if block.get("thoughtSignature"):
                raise SDKError("T20 已移除带原生签名的未执行工具，无法忠实续聊")
            return {}
    elif block.get("type") == "tool_use" and block.get("id") not in calls:
        return {}
    return block


def _result_message(
    session: SDKSession, message: JsonObject, identity: tuple[str, str], *, gemini: bool
) -> JsonObject:
    identifier, name = identity
    response = finite_object(message.get("result"))
    block: JsonObject = {
        "type": "tool_result",
        "tool_use_id": identifier,
        "content": dumps(response),
    }
    if gemini:
        function: JsonObject = {"name": name, "response": response}
        native_id = session.native_ids[identifier]
        if native_id is not None:
            function["id"] = native_id
        block = {"functionResponse": function}
    return _content("user", [block], gemini=gemini)


def _content(role: str, blocks: list[JsonObject], *, gemini: bool) -> JsonObject:
    if gemini:
        if role == "assistant":
            role = "model"
        return {"role": role, "parts": list(blocks)}
    return {"role": role, "content": [_anthropic_block(block) for block in blocks]}


def _anthropic_block(block: JsonObject) -> JsonObject:
    if "type" not in block:
        return {"type": "text", **block}
    return block


def _append(result: list[JsonObject], message: JsonObject, *, gemini: bool) -> None:
    key = "content"
    if gemini:
        key = "parts"
    if result and result[-1]["role"] == message["role"]:
        result[-1][key] = [*objects(result[-1][key]), *objects(message[key])]
        return
    result.append(message)


def _complete(pending: dict[str, str]) -> None:
    if pending:
        raise SDKError("工具调用缺少对应结果")


def tool_call(value: JsonObject, known: frozenset[str]) -> tuple[str, str]:
    """输出调用名称必须来自 T18 声明，不猜工具名。"""
    identifier = required_text(value.get("id"))
    name = required_text(value.get("name"))
    if name not in known:
        raise ValueError("供应商返回未知工具")
    return identifier, name
