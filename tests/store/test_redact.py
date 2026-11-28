import json

import pytest
from hypothesis import given
from hypothesis import strategies as st
from store_fixtures import call, event

from pkddz.store import (
    REDACTED,
    ActionRequest,
    append_events,
    append_llm_call,
    read_action_request,
    read_events,
    read_llm_calls,
    redact,
)


@pytest.mark.parametrize(
    "credential",
    [
        "sk-synthetic_123-ABC",
        "sk-proj-synthetic_key",
        "sk-ant-api03-synthetic",
        "AIzaSynthetic_123-ABC",
        "Bearer SYNTHETIC.token-123",
    ],
)
def test_known_synthetic_credential_formats_are_redacted(credential):
    result = redact(f"error: {credential}; done")
    assert credential not in result
    assert REDACTED in result
    assert result.endswith("; done")


def test_recursive_redaction_handles_keys_values_and_explicit_secrets():
    original = {"plain": [None, True, 1, 1.5, {"custom-secret": "custom-secret-long"}]}
    result = redact(original, secrets=("", "custom-secret", "custom-secret-long"))
    assert result == {"plain": [None, True, 1, 1.5, {REDACTED: REDACTED}]}
    assert original["plain"][-1] == {"custom-secret": "custom-secret-long"}


def test_database_content_is_redacted_before_commit(database, tmp_path):
    credential = "synthetic-private-value"
    raw = event()
    raw["payload"]["prompt_version"] = f"v1 sk-synthetic-key {credential}"
    append_events(
        database,
        "g",
        [raw],
        request=ActionRequest(
            request_id="r",
            response={"error": f"AIzaSyntheticTest {credential}"},
        ),
        secrets=(credential,),
    )
    log = call().model_copy(
        update={
            "request": {
                "authorization": "Bearer SYNTHETIC.token",
                "private": credential,
            },
            "response": {"text": "sk-ant-synthetic-key"},
            "error": f"failed {credential}",
        }
    )
    append_llm_call(database, log, secrets=(credential,))
    assert REDACTED in read_events(database, "g")[0]["payload"]["prompt_version"]
    assert read_action_request(database, "g", "r") == {
        "error": f"{REDACTED} {REDACTED}",
    }
    persisted = read_llm_calls(database, "g")[0]
    assert persisted.error == f"failed {REDACTED}"
    assert persisted.response == {"text": REDACTED}
    assert persisted.request["authorization"] == f"Bearer {REDACTED}"
    assert credential.encode() not in (tmp_path / "store.sqlite-wal").read_bytes()
    database.close()
    assert credential.encode() not in (tmp_path / "store.sqlite").read_bytes()
    assert raw["payload"]["prompt_version"].endswith(credential)


JSON_VALUES = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(),
    lambda child: (
        st.lists(child, max_size=5) | st.dictionaries(st.text(), child, max_size=5)
    ),
    max_leaves=20,
)


@given(JSON_VALUES)
def test_redaction_is_idempotent_and_preserves_json_validity(value):
    once = redact(value, secrets=("synthetic-private-key",))
    assert redact(once, secrets=("synthetic-private-key",)) == once
    assert json.loads(json.dumps(once)) == once
