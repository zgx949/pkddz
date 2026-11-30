"""审查 B1–B3：发现凭据和复制 JSON 均须在同一安全边界内。"""

import json

import pytest

from pkddz.store import redact_dialogue

MARKER = "syntheticopaque123"


@pytest.mark.parametrize(
    "input_data,error",
    [
        ({"headers": [["x-api-key", MARKER]]}, None),
        ({"headers": [["Authorization", "Bearer " + MARKER]]}, None),
        ({}, r"HTTP error: \"token\": \"syntheticopaque123\""),
        ({}, r'HTTP error: \\"api_key\\": \\"syntheticopaque123\\"'),
        ({}, "Authorization: Bearer " + MARKER),
        ({}, "stack: Bearer " + MARKER),
    ],
)
def test_all_header_and_trace_shapes_remove_repeated_bare_secret(input_data, error):
    value = {"request": input_data, "error": error, "response": {"text": MARKER}}
    clean = redact_dialogue(value)
    assert isinstance(clean, dict)
    assert MARKER not in json.dumps(clean)
    assert "[REDACTED]" in json.dumps(clean)


def test_shared_container_is_revisited_when_it_becomes_a_secret_field():
    shared = {"value": MARKER}
    value = {"request": {"public": shared, "secret": shared}, "response": MARKER}
    assert MARKER not in json.dumps(redact_dialogue(value))


def test_cycles_fail_closed_instead_of_raising_or_leaking():
    cycle = []
    cycle.extend([MARKER, cycle])
    clean = redact_dialogue({"request": cycle, "response": MARKER})
    assert MARKER not in json.dumps(clean)
    assert len(json.dumps(clean)) < 256


def test_1200_levels_are_bounded_before_copy_or_string_collection():
    value = {"token": MARKER}
    for _index in range(1200):
        value = {"layer": value}
    clean = redact_dialogue({"request": {"credentials": value}, "response": MARKER})
    assert MARKER not in json.dumps(clean)
    assert len(json.dumps(clean)) < 256


@pytest.mark.parametrize("empty", [[], "", {}, None])
def test_many_zero_content_nodes_have_a_fixed_discovery_and_copy_budget(empty):
    value = {
        "request": {"content": [empty] * 100000},
        "response": MARKER,
        "error": {"token": MARKER},
    }
    clean = redact_dialogue(value)
    assert MARKER not in json.dumps(clean)
    assert len(json.dumps(clean)) < 256


def test_nested_json_strings_share_depth_and_keep_hidden_credentials_closed():
    value = json.dumps({"token": MARKER})
    for _index in range(40):
        value = json.dumps({"text": value})
        if len(value) > 20000:
            break
    clean = redact_dialogue({"request": value, "response": MARKER})
    assert MARKER not in json.dumps(clean)
    assert len(json.dumps(clean)) < 256
