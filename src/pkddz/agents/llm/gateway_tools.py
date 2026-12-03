"""agents 层将冻结工具输入声明机械包装为网关原生协议。"""

from pkddz.agents.audit.agent_messages import object_copy
from pkddz.agents.bidding.bid_schema import export_bid_openai_tools
from pkddz.agents.llm.sdk_config import SDKConfig
from pkddz.agents.tooling.schema_export import (
    export_anthropic_tools,
    export_gemini_tools,
    export_openai_tools,
)
from pkddz.store import JsonObject


def gateway_tools(config: SDKConfig) -> list[JsonObject]:
    """只为显式网关选择 bid-v1/play-v1，不修改原导出及工具模型。"""
    profile = config.gateway
    if profile is None:
        raise ValueError("需要显式网关配置")
    return protocol_tools(profile.protocol, config.tool_profile)


def protocol_tools(protocol: str, tool_profile: str) -> list[JsonObject]:
    """机械包装已冻结的工具schema，不读取凭据或构造客户端。"""
    tools = export_openai_tools()
    if tool_profile == "bid-v1":
        tools = export_bid_openai_tools()
    if protocol == "chat_completions":
        return tools
    if protocol == "responses":
        return [flatten(tool) for tool in tools]
    if tool_profile == "play-v1":
        return _play_tools(protocol)
    result: list[JsonObject] = [
        {"functionDeclarations": [_gemini(tool) for tool in tools]}
    ]
    if protocol == "messages":
        result = [_anthropic(tool) for tool in tools]
    return result


def _play_tools(protocol: str) -> list[JsonObject]:
    if protocol == "messages":
        return export_anthropic_tools()
    return export_gemini_tools()


def flatten(tool: JsonObject) -> JsonObject:
    """Responses 使用平铺 function，输入 JSON Schema 不变。"""
    return {"type": "function", **object_copy(tool["function"])}


def _anthropic(tool: JsonObject) -> JsonObject:
    function = object_copy(tool["function"])
    return {
        "name": function["name"],
        "description": function["description"],
        "input_schema": function["parameters"],
        "strict": False,
    }


def _gemini(tool: JsonObject) -> JsonObject:
    function = object_copy(tool["function"])
    return {
        "name": function["name"],
        "description": function["description"],
        "parametersJsonSchema": function["parameters"],
    }
