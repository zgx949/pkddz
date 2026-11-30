"""只读监控脱敏独立于落盘格式，覆盖凭据重复值与有界正文。"""

import json

import pytest

from pkddz.store import redact_dialogue


@pytest.mark.parametrize(
    "key",
    [
        "api_key",
        "API-KEY",
        "Authorization",
        "x-api-key",
        "token",
        "access_token",
        "client_secret",
        "password",
        "credentials",
    ],
)
def test_sensitive_field_and_repeated_value_are_removed(key):
    value = {
        "request": {"nested": [{key: "opaque-credential-123"}]},
        "response": {"text": "opaque-credential-123"},
        "error": "opaque-credential-123",
    }
    clean = redact_dialogue(value)
    assert "opaque-credential-123" not in json.dumps(clean)
    assert value["response"]["text"] == "opaque-credential-123"


@pytest.mark.parametrize(
    "text",
    [
        'request failed {"api_key": "opaque-embedded-123"}',
        "token=opaque-embedded-123",
        "secret: 'opaque-embedded-123'",
        "Authorization: Bearer opaque-embedded-123",
    ],
)
def test_credentials_inside_non_json_error_text(text):
    clean = redact_dialogue({"error": text})
    assert "opaque-embedded-123" not in json.dumps(clean)


def test_large_request_does_not_hide_response_tools_or_error():
    request = {"messages": [{"role": "user", "content": "x" * 200000}] * 20}
    clean = redact_dialogue(
        {
            "request": request,
            "response": {
                "tool_calls": [{"name": "submit_action", "arguments": {"move": "3333"}}]
            },
            "error": {"message": "readable fault"},
        }
    )
    assert clean["response"]["tool_calls"][0]["name"] == "submit_action"
    assert clean["error"]["message"] == "readable fault"
    assert len(json.dumps(clean)) < 150000


def test_serialized_credentials_and_bearer_value_are_redacted_everywhere():
    value = {
        "request": {
            "serialized": json.dumps(
                {"token": "opaque-serialized", "authorization": "Bearer opaque-auth"}
            )
        },
        "response": {"text": "opaque-serialized opaque-auth"},
    }
    clean = redact_dialogue(value)
    assert "opaque-serialized" not in json.dumps(clean)
    assert "opaque-auth" not in json.dumps(clean)


def test_large_provider_raw_preserves_normalized_text_and_tools():
    value = {
        "response": {
            "raw": {"chunks": ["x" * 200000] * 20},
            "text": "readable model text",
            "tool_calls": [{"name": "submit_action", "arguments": {"move": "3333"}}],
        }
    }
    clean = redact_dialogue(value)
    assert clean["response"]["text"] == "readable model text"
    assert clean["response"]["tool_calls"][0]["arguments"]["move"] == "3333"
