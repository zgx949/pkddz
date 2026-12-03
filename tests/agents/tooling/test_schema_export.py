"""FR-AGT-02：四原生声明、已审快照、真实 T17 样本与离线 SDK 边界。"""

import json
import multiprocessing
from copy import deepcopy
from decimal import Decimal
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from pydantic import (
    BaseModel,
    ValidationError,
    computed_field,
    field_serializer,
    model_serializer,
)
from tests.agents.tooling.schema_import_probe import check_export
from tests.agents.tooling.schema_sdk_support import (
    invalid_declaration,
    validate_declaration,
    validate_mcp_list,
    validate_mcp_response,
)
from tests.agents.tooling.schema_support import (
    EMOTIONS,
    EXPORTERS,
    NAMES,
    PATTERNS,
    REASONS,
    SUBMIT,
    check_references,
    declarations,
    encoded,
    inputs,
    mutable_ids,
    outputs,
    resolve,
    validate_response,
)
from tests.agents.tooling.tool_support import Table

from pkddz.agents import TOOL_DEFINITIONS, SubmitActionArgs, SubmitActionResult
from pkddz.agents.tooling import schema_export as export_module
from pkddz.agents.tooling.schema_export import export_result_schemas
from pkddz.agents.tooling.schema_results import result_schema
from pkddz.agents.tooling.tool_models import ToolDefinition

SNAPSHOTS = Path(__file__).parents[1] / "snapshots"


@pytest.fixture(params=EXPORTERS, ids=[entry[0] for entry in EXPORTERS])
def exported(request):
    provider, exporter = request.param
    return provider, exporter, exporter()


@pytest.fixture
def table(tmp_path):
    instance = Table(tmp_path / "schema.db")
    yield instance
    instance.close()


def test_reviewed_snapshot_and_repeated_export_are_exact(exported):
    provider, exporter, tools = exported
    expected = (SNAPSHOTS / f"t18-{provider}.json").read_text(encoding="utf-8")
    assert encoded(tools) == expected
    assert encoded(exporter()) == expected
    assert encoded(exporter()) == expected
    assert json.loads(expected) == tools


def test_five_names_descriptions_and_full_input_source_preserved(exported):
    provider, _, tools = exported
    declared = declarations(provider, tools)
    assert tuple(tool["name"] for tool in declared) == NAMES
    assert [tool["description"] for tool in declared] == [
        tool.description for tool in TOOL_DEFINITIONS
    ]
    schemas = inputs(provider, tools)
    for definition in TOOL_DEFINITIONS:
        schema = schemas[definition.name]
        assert schema == definition.parameters.model_json_schema(mode="validation")
        assert schema["type"] == "object"
        assert schema["additionalProperties"] is False
        assert "seat" not in schema["properties"]
        assert not Draft202012Validator(schema).is_valid({"seat": 1})
        check_references(schema)


def test_reviewed_paging_required_enums_defaults_and_nullability(exported):
    provider, _, tools = exported
    schemas = inputs(provider, tools)
    page = schemas["list_legal_actions"]
    assert page.get("required", []) == []
    assert set(page["properties"]) == {"kind", "page", "page_size"}
    assert page["properties"]["page"] == {
        "default": 1,
        "minimum": 1,
        "title": "Page",
        "type": "integer",
    }
    size = page["properties"]["page_size"]
    assert (size["minimum"], size["maximum"], size["default"]) == (1, 200, 50)
    assert page["$defs"]["PatternKind"]["enum"] == PATTERNS
    assert page["properties"]["kind"]["default"] is None
    assert {"type": "null"} in page["properties"]["kind"]["anyOf"]
    for name in ("get_rules", "get_observation", "get_card_counter"):
        assert schemas[name]["properties"] == {}
        assert schemas[name].get("required", []) == []


def test_reviewed_submit_required_lengths_and_enum(exported):
    provider, _, tools = exported
    schema = inputs(provider, tools)["submit_action"]
    fields = schema["properties"]
    assert schema["required"] == ["turn_id", "request_id", "cards"]
    assert set(fields) == {
        "turn_id",
        "request_id",
        "cards",
        "taunt",
        "emotion",
        "reason",
    }
    assert resolve(schema, fields["turn_id"]["$ref"]) == {
        "minimum": 0,
        "type": "integer",
    }
    assert fields["request_id"]["maxLength"] == 64
    assert schema["$defs"]["Emotion"]["enum"] == EMOTIONS
    for name, length in (("taunt", 30), ("reason", 40)):
        assert {"maxLength": length, "type": "string"} in fields[name]["anyOf"]
        assert {"type": "null"} in fields[name]["anyOf"]
        assert fields[name]["default"] is None
    assert {"type": "null"} in fields["emotion"]["anyOf"]


@pytest.mark.parametrize(
    ("name", "arguments", "is_valid"),
    [
        ("get_rules", {}, True),
        ("get_observation", {}, True),
        ("get_card_counter", {}, True),
        ("list_legal_actions", {}, True),
        ("list_legal_actions", {"kind": None, "page": 1, "page_size": 200}, True),
        ("list_legal_actions", {"kind": "plane_with_pairs", "page": 999}, True),
        ("list_legal_actions", {"page": 0}, False),
        ("list_legal_actions", {"page_size": 0}, False),
        ("list_legal_actions", {"page_size": 201}, False),
        ("list_legal_actions", {"page_size": "50"}, False),
        ("list_legal_actions", {"page": True}, False),
        ("list_legal_actions", {"page": None}, False),
        ("list_legal_actions", {"kind": "suggested"}, False),
        ("submit_action", SUBMIT, True),
        (
            "submit_action",
            {**SUBMIT, "taunt": None, "emotion": None, "reason": None},
            True,
        ),
        (
            "submit_action",
            {
                **SUBMIT,
                "request_id": "r" * 64,
                "taunt": "字" * 30,
                "reason": "字" * 40,
                "emotion": "happy",
            },
            True,
        ),
        ("submit_action", {}, False),
        ("submit_action", {"request_id": "r", "cards": "3"}, False),
        ("submit_action", {"turn_id": 1, "cards": "3"}, False),
        ("submit_action", {"turn_id": 1, "request_id": "r"}, False),
        ("submit_action", {**SUBMIT, "turn_id": -1}, False),
        ("submit_action", {**SUBMIT, "turn_id": True}, False),
        ("submit_action", {**SUBMIT, "cards": None}, False),
        ("submit_action", {**SUBMIT, "request_id": "r" * 65}, False),
        ("submit_action", {**SUBMIT, "taunt": "字" * 31}, False),
        ("submit_action", {**SUBMIT, "reason": "字" * 41}, False),
        ("submit_action", {**SUBMIT, "emotion": "recommended"}, False),
    ],
)
def test_all_protocol_input_constraints(exported, name, arguments, *, is_valid):
    provider, _, tools = exported
    schema = inputs(provider, tools)[name]
    assert Draft202012Validator(schema).is_valid(arguments) is is_valid


def test_results_keep_q018_required_ok_optional_boolean_and_all_references(exported):
    provider, _, tools = exported
    schemas = outputs(provider, tools)
    assert tuple(schemas) == NAMES
    for schema in schemas.values():
        check_references(schema)
    for definition in TOOL_DEFINITIONS[:4]:
        assert schemas[definition.name] == definition.result.model_json_schema(
            mode="serialization"
        )
    assert schemas == export_result_schemas()
    result = schemas["submit_action"]
    assert "root" not in result.get("properties", {})
    assert result["$defs"]["ReasonCode"]["enum"] == REASONS
    assert result["discriminator"]["propertyName"] == "ok"
    for name in ("SubmitActionSuccess", "SubmitActionFailure"):
        branch = result["$defs"][name]
        assert branch["additionalProperties"] is False
        assert "ok" in branch["required"]
        assert "duplicate" not in branch["required"]
        assert branch["properties"]["duplicate"] == {
            "default": False,
            "title": "Duplicate",
            "type": "boolean",
        }
    assert result["$defs"]["SubmitActionSuccess"]["properties"]["ok"]["const"] is True
    assert result["$defs"]["SubmitActionFailure"]["properties"]["ok"]["const"] is False


def test_official_sdk_accepts_declarations_without_constraint_loss(exported):
    provider, _, tools = exported
    assert validate_declaration(provider, tools) == tools
    declared = declarations(provider, tools)
    if provider in ("openai", "anthropic"):
        assert all(tool["strict"] is False for tool in declared)
    if provider == "gemini":
        assert all(
            "parameters" not in tool and "response" not in tool for tool in declared
        )
    if provider == "mcp":
        validate_mcp_list(tools)


def test_official_sdk_rejects_malformed_declarations(exported):
    provider, _, tools = exported
    with pytest.raises(ValidationError):
        validate_declaration(provider, invalid_declaration(provider, tools))


def test_returns_fresh_deep_data_across_calls_protocols_and_result_schemas(exported):
    provider, exporter, tools = exported
    baseline = encoded(tools)
    assert mutable_ids(tools).isdisjoint(mutable_ids(exporter()))
    assert mutable_ids(tools).isdisjoint(mutable_ids(export_result_schemas()))
    other_exports = [other() for _, other in EXPORTERS]
    assert mutable_ids(tools).isdisjoint(mutable_ids(other_exports))
    inputs(provider, tools)["submit_action"]["$defs"]["Emotion"]["enum"].clear()
    assert encoded(exporter()) == baseline
    results = export_result_schemas()
    results["submit_action"]["$defs"].clear()
    assert "SubmitActionSuccess" in export_result_schemas()["submit_action"]["$defs"]


async def test_real_t17_queries_success_failure_and_owner_replay(exported, table):
    provider, _, tools = exported
    schemas = outputs(provider, tools)
    for name in NAMES[:4]:
        response = await table.sessions[0].dispatch(name, {})
        validate_response(schemas, name, response)
        validate_mcp_response(response)
    failure = await table.submit(0, "?", "bad")
    replay_failure = await table.submit(0, "3", "bad")
    success = await table.submit(0, "3", "good")
    replay_success = await table.submit(0, "?", "good")
    assert failure["ok"] is False and success["ok"] is True
    assert "duplicate" not in failure and "duplicate" not in success
    assert replay_failure == {**failure, "duplicate": True}
    assert replay_success == {**success, "duplicate": True}
    for response in (failure, replay_failure, success, replay_success):
        validate_response(schemas, "submit_action", response)
        validate_mcp_response(response)
    observed = await table.sessions[1].dispatch("get_observation", {})
    validate_response(schemas, "get_observation", observed)
    assert observed["last_move"] is not None and observed["history"]


async def test_output_schemas_reject_corrupt_real_samples(exported, table):
    provider, _, tools = exported
    schemas = outputs(provider, tools)
    for name in NAMES[:4]:
        response = await table.sessions[0].dispatch(name, {})
        assert not Draft202012Validator(schemas[name]).is_valid(
            {**response, "extra": 1}
        )
        assert not Draft202012Validator(schemas[name]).is_valid({})
    failure = await table.submit(0, "?", "failure")
    validator = Draft202012Validator(schemas["submit_action"])
    for patch in (
        {"duplicate": None},
        {"duplicate": 1},
        {"ok": True},
        {"reason_code": "DUPLICATE"},
        {"attempts_left": -1},
        {"extra": 1},
    ):
        assert not validator.is_valid({**failure, **patch})
    without_ok = deepcopy(failure)
    del without_ok["ok"]
    assert not validator.is_valid(without_ok)
    assert "ok" in SubmitActionResult.model_validate(failure).model_dump(mode="json")


def test_schema_constraints_do_not_claim_runtime_truncation_or_game_validation():
    args = {**SUBMIT, "cards": "?", "taunt": "字" * 31, "reason": "字" * 41}
    validated = SubmitActionArgs.model_validate(args)
    assert validated.taunt == "字" * 30 and validated.reason == "字" * 40
    validator = Draft202012Validator(SubmitActionArgs.model_json_schema())
    assert not validator.is_valid(args)
    assert validator.is_valid({**SUBMIT, "cards": "?"})


class _DifferentOutput(BaseModel):
    value: Decimal

    @field_serializer("value")
    def value_text(self, value: Decimal) -> str:
        return str(value)

    @computed_field
    @property
    def computed(self) -> str:
        return "output only"


class _WrappedOutput(BaseModel):
    @model_serializer
    def serialize_value(self) -> str:
        return "output string"


@pytest.mark.parametrize("model", [_DifferentOutput, _WrappedOutput])
def test_output_mode_preserves_other_serializers_and_computed_fields(
    model, monkeypatch
):
    original = TOOL_DEFINITIONS[0]
    definition = ToolDefinition(
        original.name, original.description, original.parameters, model
    )
    monkeypatch.setattr(export_module, "TOOL_DEFINITIONS", (definition,))
    schema = result_schema(definition)
    assert schema == model.model_json_schema(mode="serialization")
    assert schema != model.model_json_schema(mode="validation")
    assert export_result_schemas() == {definition.name: schema}


def test_cold_import_and_exports_have_no_io_environment_or_sdk_side_effects():
    context = multiprocessing.get_context("spawn")
    receiver, sender = context.Pipe(duplex=False)
    process = context.Process(target=check_export, args=(sender,))
    process.start()
    sender.close()
    try:
        assert receiver.poll(20)
        assert receiver.recv() == "ok"
        process.join(timeout=20)
        assert process.exitcode == 0
    finally:
        receiver.close()
        if process.is_alive():
            process.terminate()
            process.join(timeout=20)
