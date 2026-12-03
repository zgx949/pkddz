"""agents 层纯导出：同一五工具模型生成四种原生声明，不执行工具或 SDK。

OpenAI 使用 Chat Completions tools，Anthropic 使用 Messages tools；两者没有
工具结果 Schema 声明字段，可另取 export_result_schemas 做本地校验。Gemini 使用
原生 JSON Schema 入口，MCP 使用 2026-07-28 的 Tool 描述（不含传输封套）。
声明保留 Schema 约束；模型生成和运行时业务校验仍由各适配器及 T17 负责。
"""

from pydantic import JsonValue, TypeAdapter

from pkddz.agents.tooling.schema_results import result_schema
from pkddz.agents.tooling.tool_models import TOOL_DEFINITIONS, ToolDefinition

__all__ = [
    "export_anthropic_tools",
    "export_gemini_tools",
    "export_mcp_tools",
    "export_openai_tools",
    "export_result_schemas",
]


def _parameters(definition: ToolDefinition) -> dict[str, JsonValue]:
    schema = definition.parameters.model_json_schema(mode="validation")
    return TypeAdapter(dict[str, JsonValue]).validate_python(schema)


def _openai_tool(definition: ToolDefinition) -> dict[str, JsonValue]:
    return {
        "type": "function",
        "function": {
            "name": definition.name,
            "description": definition.description,
            "parameters": _parameters(definition),
            "strict": False,
        },
    }


def export_openai_tools() -> list[dict[str, JsonValue]]:
    """返回新的 OpenAI Chat Completions tools；显式关闭会改变可选语义的 strict。"""
    return [_openai_tool(definition) for definition in TOOL_DEFINITIONS]


def export_anthropic_tools() -> list[dict[str, JsonValue]]:
    """返回新的 Anthropic Messages tools，保留可选、null 和全部输入约束。"""
    return [
        {
            "name": definition.name,
            "description": definition.description,
            "input_schema": _parameters(definition),
            "strict": False,
        }
        for definition in TOOL_DEFINITIONS
    ]


def _gemini_function(definition: ToolDefinition) -> JsonValue:
    return {
        "name": definition.name,
        "description": definition.description,
        "parametersJsonSchema": _parameters(definition),
        "responseJsonSchema": result_schema(definition),
    }


def export_gemini_tools() -> list[dict[str, JsonValue]]:
    """返回新的 Gemini tools（REST 别名），使用互斥的原生 JSON Schema 入口。"""
    return [
        {
            "functionDeclarations": [
                _gemini_function(definition) for definition in TOOL_DEFINITIONS
            ]
        }
    ]


def export_mcp_tools() -> list[dict[str, JsonValue]]:
    """返回新的 MCP 2026-07-28 tools/list 描述；outputSchema 对应 structuredContent。"""
    return [
        {
            "name": definition.name,
            "description": definition.description,
            "inputSchema": _parameters(definition),
            "outputSchema": result_schema(definition),
        }
        for definition in TOOL_DEFINITIONS
    ]


def export_result_schemas() -> dict[str, dict[str, JsonValue]]:
    """返回五工具的新结果 Schema，供无原生结果声明的协议做本地校验。"""
    return {
        definition.name: result_schema(definition) for definition in TOOL_DEFINITIONS
    }
