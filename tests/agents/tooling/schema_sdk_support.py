"""仅使用已锁定官方 SDK 类型进行离线声明校验，不构造客户端。"""

import json
from copy import deepcopy

from anthropic.types import ToolParam
from google.genai.types import Tool as GeminiTool
from mcp.types import CallToolResult, ListToolsResult, Tool
from openai.types.chat import ChatCompletionFunctionToolParam
from pydantic import TypeAdapter


def validate_declaration(provider, exported):
    if provider == "openai":
        adapter = TypeAdapter(list[ChatCompletionFunctionToolParam])
        validated = adapter.validate_python(exported)
        return adapter.dump_python(validated, mode="json")
    if provider == "anthropic":
        adapter = TypeAdapter(list[ToolParam])
        validated = adapter.validate_python(exported)
        return adapter.dump_python(validated, mode="json")
    if provider == "gemini":
        return [
            GeminiTool.model_validate(tool).model_dump(
                mode="json", by_alias=True, exclude_none=True
            )
            for tool in exported
        ]
    return [mcp_tool(tool) for tool in exported]


def mcp_tool(tool):
    validated = Tool.model_validate(tool)
    return {
        key: value
        for key, value in validated.model_dump(
            mode="json", by_alias=True, exclude_none=True
        ).items()
        if key in tool
    }


def validate_mcp_list(exported):
    result = ListToolsResult.model_validate(
        {"tools": exported, "resultType": "complete"}
    )
    assert len(result.tools) == 5
    assert result.model_dump(mode="json", by_alias=True)["resultType"] == "complete"


def validate_mcp_response(response):
    result = CallToolResult.model_validate(
        {
            "resultType": "complete",
            "content": [{"type": "text", "text": json.dumps(response)}],
            "structuredContent": response,
            "isError": False,
        }
    )
    wire = result.model_dump(mode="json", by_alias=True, exclude_none=True)
    assert wire["structuredContent"] == response
    assert json.loads(wire["content"][0]["text"]) == response
    assert wire["isError"] is False


def invalid_declaration(provider, tools):
    invalid = deepcopy(tools)
    if provider == "openai":
        del invalid[0]["function"]["name"]
    elif provider == "gemini":
        invalid[0]["functionDeclarations"] = "not an array"
    else:
        del invalid[0]["name"]
    return invalid
