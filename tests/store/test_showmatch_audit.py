"""S1 独立审计 sink 的完整脱敏、精确费用和 attempt 重试。"""

from concurrent.futures import ThreadPoolExecutor

import pytest
from test_showmatch import journal

from pkddz.store import LlmCall, showmatch, showmatch_audit


def call(*, attempt="attempt-1", complete=True):
    usage = {"input_tokens": 123, "output_tokens": 7, "cached_input_tokens": 11}
    cost, exact = 0.000123456789, "0.000123456789"
    if not complete:
        usage, cost, exact = None, 0.0, None
    return LlmCall(
        game_id="store-s1",
        turn_id=1,
        seat=0,
        agent_id="actor-0",
        request={
            "request_id": "request-1",
            "attempt_id": attempt,
            "model_id": "offline-model",
            "messages": [{"content": "Bearer synthetic-key"}],
            "tools": [{"name": "submit_bid"}],
            "params": {"secret": "explicit-secret"},
        },
        response={
            "raw": {"api_key": "sk-synthetic-credential"},
            "text": "explicit-secret",
            "tool_calls": [{"name": "submit_bid", "args": {"action": "call"}}],
            "usage": usage,
            "accounting": {
                "complete": complete,
                "exact_cost_usd": exact,
                "usd_per_million": {
                    "input": "0.1",
                    "output": "0.2",
                    "cached_input": "0.01",
                },
            },
        },
        input_tokens=123,
        output_tokens=7,
        cost_usd=cost,
        latency_ms=321,
        error="synthetic explicit-secret",
        ts="2026-11-29T00:00:00Z",
    )


def test_complete_redacted_attempt_replay_and_frozen_disk(tmp_path):
    owner = journal(tmp_path)
    sink = showmatch_audit.ShowmatchAuditSink(owner, lambda: 0)
    original = call()
    seq = sink.append_call(original, ("explicit-secret",))
    assert seq == 1
    assert sink.append_call(original, ("explicit-secret",)) == seq
    assert len(owner.journal.records) == 2
    text = owner.path.read_text()
    assert "explicit-secret" not in text and "sk-synthetic-credential" not in text
    assert "synthetic-key" not in text and "[REDACTED]" in text
    stored = sink.read_calls("store-s1")[0]
    assert stored.input_tokens == 123 and stored.output_tokens == 7
    assert stored.response["usage"]["cached_input_tokens"] == 11
    assert stored.response["accounting"]["exact_cost_usd"] == "0.000123456789"
    assert stored.request["tools"] == original.request["tools"]
    stored.request["tools"].clear()
    assert sink.read_calls("store-s1")[0].request["tools"]
    assert original.response["text"] == "explicit-secret"
    assert showmatch.read_showmatch_journal(owner.path) == owner.journal
    owner.close()


@pytest.mark.parametrize(
    "change",
    [
        {"seat": 1},
        {"agent_id": "other"},
        {"cost_usd": 0.1},
        {"input_tokens": 9},
        {"game_id": "other"},
    ],
)
def test_attempt_conflicts_or_inconsistent_call_rejected(tmp_path, change):
    owner = journal(tmp_path)
    sink = showmatch_audit.ShowmatchAuditSink(owner, lambda: 0)
    sink.append_call(call(), ("explicit-secret",))
    before = owner.path.read_bytes()
    changed = LlmCall.model_validate(dict(call().model_dump(mode="json"), **change))
    with pytest.raises(ValueError):
        sink.append_call(changed, ("explicit-secret",))
    assert owner.path.read_bytes() == before
    owner.close()


def test_unknown_usage_remains_explicit_not_free(tmp_path):
    owner = journal(tmp_path)
    sink = showmatch_audit.ShowmatchAuditSink(owner, lambda: 0)
    sink.append_call(call(complete=False), ("explicit-secret",))
    stored = sink.read_calls("store-s1")[0]
    assert stored.response["accounting"]["complete"] is False
    assert stored.response["accounting"]["exact_cost_usd"] is None
    assert stored.response["usage"] is None
    owner.close()


@pytest.mark.parametrize("exact", ["NaN", "Infinity", "-1", "not-amount", None])
def test_exact_accounting_rejects_nonfinite_or_missing(tmp_path, exact):
    owner = journal(tmp_path)
    sink = showmatch_audit.ShowmatchAuditSink(owner, lambda: 0)
    raw = call().model_dump(mode="json")
    raw["response"]["accounting"]["exact_cost_usd"] = exact
    with pytest.raises(ValueError):
        sink.append_call(LlmCall.model_validate(raw), ("explicit-secret",))
    assert len(owner.journal.records) == 1
    owner.close()


def test_atomic_failure_does_not_claim_saved_or_retry_provider(tmp_path, monkeypatch):
    owner = journal(tmp_path)
    sink = showmatch_audit.ShowmatchAuditSink(owner, lambda: 0)
    before = owner.path.read_bytes()
    original = showmatch.os.replace
    monkeypatch.setattr(showmatch.os, "replace", fail_io)
    with pytest.raises(OSError):
        sink.append_call(call(), ("explicit-secret",))
    assert owner.path.read_bytes() == before
    monkeypatch.setattr(showmatch.os, "replace", original)
    with pytest.raises(ValueError):
        sink.append_call(call(), ("explicit-secret",))
    assert sink.read_calls("store-s1") == ()
    assert len(showmatch.read_showmatch_journal(owner.path).records) == 1


def fail_io(*_args, **_kwargs):
    raise OSError("injected audit atomic failure")


@pytest.mark.parametrize("field", ["game_id", "agent_id"])
def test_secret_identity_rejection_never_echoes_secret(tmp_path, field):
    owner = journal(tmp_path)
    sink = showmatch_audit.ShowmatchAuditSink(owner, lambda: 0)
    raw = call().model_dump(mode="json")
    raw[field] = "explicit-secret"
    with pytest.raises(ValueError) as caught:
        sink.append_call(LlmCall.model_validate(raw), ("explicit-secret",))
    assert "explicit-secret" not in str(caught.value)
    owner.close()


def test_audit_never_opens_sqlite_or_changes_schema(tmp_path):
    owner = journal(tmp_path)
    sink = showmatch_audit.ShowmatchAuditSink(owner, lambda: 0)
    sink.append_call(call(), ("explicit-secret",))
    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "journal.json",
        "journal.json.lock",
    ]
    owner.close()


def test_restart_sink_has_readonly_capability_and_no_repair(tmp_path):
    owner = journal(tmp_path)
    sink = showmatch_audit.ShowmatchAuditSink(owner, lambda: 0)
    sink.append_call(call(), ("explicit-secret",))
    owner.close()
    before = owner.path.read_bytes()
    restart = showmatch_audit.ShowmatchAuditSink(
        showmatch.read_showmatch_journal(owner.path), lambda: 0
    )
    assert len(restart.read_calls("store-s1")) == 1
    with pytest.raises(ValueError, match="history_readonly"):
        restart.append_call(call(), ("explicit-secret",))
    assert owner.path.read_bytes() == before


def append_same_attempt(sink):
    return sink.append_call(call(), ("explicit-secret",))


def test_concurrent_same_attempt_is_one_durable_record(tmp_path):
    owner = journal(tmp_path)
    sink = showmatch_audit.ShowmatchAuditSink(owner, lambda: 0)
    with ThreadPoolExecutor(max_workers=3) as executor:
        assert list(executor.map(append_same_attempt, (sink, sink, sink))) == [1, 1, 1]
    assert len(showmatch.read_showmatch_journal(owner.path).records) == 2
    owner.close()


def test_bad_structure_error_never_echoes_private_input(tmp_path):
    owner = journal(tmp_path)
    sink = showmatch_audit.ShowmatchAuditSink(owner, lambda: 0)
    bad = call().model_copy(update={"request": "Bearer explicit-secret"})
    with pytest.raises(ValueError) as caught:
        sink.append_call(bad, ("explicit-secret",))
    assert "explicit-secret" not in str(caught.value)
    assert len(owner.journal.records) == 1
    owner.close()
