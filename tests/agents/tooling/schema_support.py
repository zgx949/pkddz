"""T18 四协议 Schema 的只读提取、引用与可变对象核验支撑。"""

import json

from jsonschema import Draft202012Validator

from pkddz.agents import TOOL_DEFINITIONS
from pkddz.agents.tooling.schema_export import (
    export_anthropic_tools,
    export_gemini_tools,
    export_mcp_tools,
    export_openai_tools,
    export_result_schemas,
)

EXPORTERS = (
    ("openai", export_openai_tools),
    ("anthropic", export_anthropic_tools),
    ("gemini", export_gemini_tools),
    ("mcp", export_mcp_tools),
)
NAMES = (
    "get_rules",
    "get_observation",
    "list_legal_actions",
    "get_card_counter",
    "submit_action",
)
PATTERNS = [
    "pass",
    "single",
    "pair",
    "triple",
    "triple_with_single",
    "triple_with_pair",
    "straight",
    "pair_straight",
    "plane",
    "plane_with_singles",
    "plane_with_pairs",
    "four_with_two_singles",
    "four_with_two_pairs",
    "bomb",
    "rocket",
]
EMOTIONS = ["neutral", "thinking", "smug", "shocked", "happy", "sad", "angry"]
REASONS = [
    "PARSE_ERROR",
    "NOT_IN_HAND",
    "INVALID_PATTERN",
    "CANNOT_BEAT",
    "MUST_PLAY",
    "STALE_TURN",
    "NOT_YOUR_TURN",
    "BUDGET_EXHAUSTED",
    "GAME_OVER",
]
SUBMIT = {"turn_id": 1, "request_id": "request", "cards": "3"}


def declarations(provider, exported):
    if provider == "gemini":
        return exported[0]["functionDeclarations"]
    if provider == "openai":
        return [tool["function"] for tool in exported]
    return exported


def inputs(provider, exported):
    key = {
        "openai": "parameters",
        "anthropic": "input_schema",
        "gemini": "parametersJsonSchema",
        "mcp": "inputSchema",
    }[provider]
    return {tool["name"]: tool[key] for tool in declarations(provider, exported)}


def outputs(provider, exported):
    if provider not in ("gemini", "mcp"):
        return export_result_schemas()
    key = "outputSchema"
    if provider == "gemini":
        key = "responseJsonSchema"
    return {tool["name"]: tool[key] for tool in declarations(provider, exported)}


def encoded(value):
    return json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def nodes(value):
    if isinstance(value, dict):
        yield value
        yield from child_nodes(value.values())
    if isinstance(value, list):
        yield from child_nodes(value)


def child_nodes(values):
    for value in values:
        yield from nodes(value)


def mutable_ids(value):
    found = set()
    if isinstance(value, dict):
        found.add(id(value))
        found.update(child_ids(value.values()))
    if isinstance(value, list):
        found.add(id(value))
        found.update(child_ids(value))
    return found


def child_ids(values):
    found = set()
    for value in values:
        found.update(mutable_ids(value))
    return found


def resolve(schema, reference):
    assert reference.startswith("#/")
    value = schema
    for part in reference[2:].split("/"):
        value = value[part.replace("~1", "/").replace("~0", "~")]
    return value


def check_references(schema):
    Draft202012Validator.check_schema(schema)
    for node in nodes(schema):
        check_node_references(schema, node)


def check_node_references(schema, node):
    if "$ref" in node:
        assert isinstance(resolve(schema, node["$ref"]), dict)
    if "discriminator" in node:
        for reference in node["discriminator"]["mapping"].values():
            assert isinstance(resolve(schema, reference), dict)


def validate_response(schemas, name, response):
    Draft202012Validator(schemas[name]).validate(response)
    definition = next(tool for tool in TOOL_DEFINITIONS if tool.name == name)
    assert (
        definition.result.model_validate(response).model_dump(mode="json") == response
    )
