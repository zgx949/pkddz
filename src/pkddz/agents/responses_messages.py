"""agents 层Responses原生历史转换，保留本会话推理条目与工具关联。"""

from pkddz.agents.sdk_json import SDKError, dumps, objects
from pkddz.agents.sdk_session import SDKSession, add_calls, match_results, message_text
from pkddz.store import JsonObject


def responses_messages(
    session: SDKSession, messages: tuple[JsonObject, ...]
) -> tuple[str, list[JsonObject]]:
    """不使用previous_response_id或跨席存储，工具结果严格配对并按序消费。"""
    system: list[str] = []
    inputs: list[JsonObject] = []
    pending: dict[str, str] = {}
    for index, message in enumerate(messages):
        if message.get("role") == "system":
            _complete(pending)
            system.append(message_text(message))
        else:
            inputs.extend(_input(session, (index, message), pending))
    _complete(pending)
    return "\n\n".join(system), inputs


def _input(
    session: SDKSession,
    indexed: tuple[int, JsonObject],
    pending: dict[str, str],
) -> list[JsonObject]:
    index, message = indexed
    if message.get("role") == "tool":
        identifier, _name = match_results(message, pending)
        return [
            {
                "type": "function_call_output",
                "call_id": identifier,
                "output": dumps(message["result"]),
            }
        ]
    _complete(pending)
    if message.get("role") == "user":
        return [{"role": "user", "content": message_text(message)}]
    if message.get("role") != "assistant":
        raise SDKError("不支持的Responses消息角色")
    blocks = session.native(index, message)
    add_calls(message, pending)
    return [block for block in blocks if _kept(block, pending)]


def _kept(block: JsonObject, pending: dict[str, str]) -> bool:
    if block.get("type") != "function_call":
        return True
    return block.get("call_id") in pending


def response_text(block: JsonObject) -> str:
    """只接收文本助手消息，拒绝refusal等不能当有效工具执行的内容。"""
    if block.get("role") != "assistant":
        raise ValueError("无效Responses角色")
    return "".join(_text(part) for part in objects(block.get("content")))


def _text(part: JsonObject) -> str:
    value = part.get("text")
    if part.get("type") != "output_text" or not isinstance(value, str):
        raise ValueError("不支持的Responses内容")
    return value


def _complete(pending: dict[str, str]) -> None:
    if pending:
        raise SDKError("Responses工具调用缺少对应结果")
