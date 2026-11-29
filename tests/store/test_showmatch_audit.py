"""S1 独立审计 sink 的完整脱敏、精确费用和 attempt 重试。"""

from concurrent.futures import ThreadPoolExecutor
from itertools import product
from threading import Event
from traceback import format_exception

import pytest
from test_showmatch import file_receipt, journal

from pkddz.store import LlmCall, StoreError, showmatch, showmatch_audit


def call(*, attempt="attempt-1", complete=True):
    prices = {"input": "0.1", "output": "0.2", "cached_input": "0.01"}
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
                "usd_per_million": prices,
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
    owner, sink = audit_sink(tmp_path)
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
    owner, sink = audit_sink(tmp_path)
    sink.append_call(call(), ("explicit-secret",))
    before = owner.path.read_bytes()
    changed = LlmCall.model_validate(dict(call().model_dump(mode="json"), **change))
    with pytest.raises(ValueError):
        sink.append_call(changed, ("explicit-secret",))
    assert owner.path.read_bytes() == before
    owner.close()


def test_unknown_usage_remains_explicit_not_free(tmp_path):
    owner, sink = audit_sink(tmp_path)
    sink.append_call(call(complete=False), ("explicit-secret",))
    stored = sink.read_calls("store-s1")[0]
    assert stored.response["accounting"]["complete"] is False
    assert stored.response["accounting"]["exact_cost_usd"] is None
    assert stored.response["usage"] is None
    owner.close()


@pytest.mark.parametrize("exact", ["NaN", "Infinity", "-1", "not-amount", None])
def test_exact_accounting_rejects_nonfinite_or_missing(tmp_path, exact):
    owner, sink = audit_sink(tmp_path)
    raw = call().model_dump(mode="json")
    raw["response"]["accounting"]["exact_cost_usd"] = exact
    with pytest.raises(ValueError):
        sink.append_call(LlmCall.model_validate(raw), ("explicit-secret",))
    assert len(owner.journal.records) == 1
    owner.close()


def test_atomic_failure_does_not_claim_saved_or_retry_provider(tmp_path, monkeypatch):
    owner, sink = audit_sink(tmp_path)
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
    owner, sink = audit_sink(tmp_path)
    raw = call().model_dump(mode="json")
    raw[field] = "explicit-secret"
    with pytest.raises(ValueError) as caught:
        sink.append_call(LlmCall.model_validate(raw), ("explicit-secret",))
    assert "explicit-secret" not in str(caught.value)
    owner.close()


def test_audit_never_opens_sqlite_or_changes_schema(tmp_path):
    owner, sink = audit_sink(tmp_path)
    sink.append_call(call(), ("explicit-secret",))
    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "journal.json",
        "journal.json.lock",
    ]
    owner.close()


def test_restart_sink_has_readonly_capability_and_no_repair(tmp_path):
    owner, sink = audit_sink(tmp_path)
    sink.append_call(call(), ("explicit-secret",))
    owner.close()
    before = owner.path.read_bytes()
    restart = readonly_sink(owner)
    assert len(restart.read_calls("store-s1")) == 1
    with pytest.raises(ValueError, match="history_readonly"):
        restart.append_call(call(), ("explicit-secret",))
    assert owner.path.read_bytes() == before


def append_same_attempt(sink):
    return sink.append_call(call(), ("explicit-secret",))


def test_concurrent_same_attempt_is_one_durable_record(tmp_path):
    owner, sink = audit_sink(tmp_path)
    with ThreadPoolExecutor(max_workers=3) as executor:
        assert list(executor.map(append_same_attempt, (sink, sink, sink))) == [1, 1, 1]
    assert len(showmatch.read_showmatch_journal(owner.path).records) == 2
    owner.close()


def test_bad_structure_error_never_echoes_private_input(tmp_path):
    owner, sink = audit_sink(tmp_path)
    bad = call().model_copy(update={"request": "Bearer explicit-secret"})
    with pytest.raises(ValueError) as caught:
        sink.append_call(bad, ("explicit-secret",))
    assert "explicit-secret" not in str(caught.value)
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert len(owner.journal.records) == 1
    owner.close()


@pytest.mark.parametrize(
    "damage", ["close", "unlink", "replace", "corrupt", "lock", "parent"]
)
def test_audit_retry_requires_live_unchanged_disk(tmp_path, damage):
    folder = tmp_path / "private"
    folder.mkdir()
    owner = journal(folder)
    sink = showmatch_audit.ShowmatchAuditSink(owner, lambda: 0)
    sink.append_call(call(), ("explicit-secret",))
    original = owner.path.read_bytes()
    if damage == "close":
        owner.close()
    elif damage == "unlink":
        owner.path.unlink()
    elif damage == "corrupt":
        owner.path.write_text("corrupt")
    elif damage == "parent":
        folder.rename(tmp_path / "old")
        folder.mkdir()
    else:
        path = owner.path
        if damage == "lock":
            path = path.with_suffix(".json.lock")
        path.rename(path.with_suffix(".old"))
        path.write_bytes(original)
    with pytest.raises((ValueError, OSError)):
        sink.append_call(call(), ("explicit-secret",))
    with pytest.raises(ValueError):
        owner.validate()


def test_audit_retry_receipt_has_no_file_publication(tmp_path, monkeypatch):
    owner, sink = audit_sink(tmp_path)
    seq = sink.append_call(call(), ("explicit-secret",))
    before = file_receipt(owner.path)
    monkeypatch.setattr(showmatch.os, "replace", fail_io)
    monkeypatch.setattr(showmatch.os, "fsync", fail_io)
    assert sink.append_call(call(), ("explicit-secret",)) == seq
    assert file_receipt(owner.path) == before
    owner.close()


@pytest.mark.parametrize("conflict", [False, True])
def test_duplicate_audit_disk_history_and_retry_are_rejected(tmp_path, conflict):
    owner, sink = audit_sink(tmp_path)
    sink.append_call(call(), ("explicit-secret",))
    raw = owner.journal.records[-1].model_dump(mode="json")
    raw["seq"] += 1
    if conflict:
        raw["payload"]["call"]["response"]["text"] = "different completion"
    showmatch.append_showmatch_batch(
        owner, raw["seq"] - 1, (showmatch.Record.model_validate(raw),)
    )
    before = owner.path.read_bytes()
    with pytest.raises(StoreError):
        sink.append_call(call(), ("explicit-secret",))
    with pytest.raises(StoreError):
        sink.read_calls("store-s1")
    owner.close()
    reader = readonly_sink(owner)
    with pytest.raises(StoreError):
        reader.read_calls("store-s1")
    assert owner.path.read_bytes() == before


@pytest.mark.parametrize("cached", [-1, True, 124, None, 1.5, "1"])
def test_cached_usage_is_strict_and_bounded_by_input(cached):
    raw = call().model_dump(mode="json")
    raw["response"]["usage"]["cached_input_tokens"] = cached
    with pytest.raises(StoreError):
        showmatch_audit.validate_audit_call(LlmCall.model_validate(raw))


@pytest.mark.parametrize("cached", [None, 0, 11, 123])
def test_cached_usage_missing_zero_and_full_input_remain_valid(cached):
    raw = call().model_dump(mode="json")
    if cached is None:
        del raw["response"]["usage"]["cached_input_tokens"]
    else:
        raw["response"]["usage"]["cached_input_tokens"] = cached
    valid = showmatch_audit.validate_audit_call(LlmCall.model_validate(raw))
    assert valid.response["accounting"]["complete"] is True


@pytest.mark.parametrize(
    "field,value",
    [
        ("messages", None),
        ("tools", False),
        ("params", "bad"),
        ("messages", [None]),
        ("tools", [1]),
        ("params", []),
        ("tools", {}),
    ],
)
def test_complete_request_requires_object_arrays_and_params(field, value):
    raw = call().model_dump(mode="json")
    raw["request"][field] = value
    with pytest.raises(StoreError):
        showmatch_audit.validate_audit_call(LlmCall.model_validate(raw))


def test_corrupt_audit_read_errors_hide_private_input_and_chain(tmp_path):
    owner = journal(tmp_path)
    private = f"Bearer {tmp_path.name}"
    bad = showmatch.Record(
        game_id="store-s1",
        seq=1,
        ts=call().ts,
        game_clock_ms=0,
        type="BidCallAudited",
        payload={
            "decision_id": 1,
            "physical_seat": 0,
            "seat_space": "physical",
            "call": private,
        },
    )
    showmatch.append_showmatch_batch(owner, 0, (bad,))
    before = owner.path.read_bytes()
    sink = showmatch_audit.ShowmatchAuditSink(owner, lambda: 0)
    assert_safe_read(sink, private)
    with pytest.raises(StoreError) as caught:
        sink.append_call(call(), ("explicit-secret",))
    assert private not in "".join(format_exception(caught.value))
    owner.close()
    reader = readonly_sink(owner)
    assert_safe_read(reader, private)
    assert owner.path.read_bytes() == before


def assert_safe_read(sink, private):
    with pytest.raises(StoreError) as caught:
        sink.read_calls("store-s1")
    text = "".join(format_exception(caught.value))
    assert private not in text and "ValidationError" not in text
    assert caught.value.__cause__ is None and caught.value.__context__ is None


def close_then_signal(owner, closed):
    owner.close()
    closed.set()


def replay_after_close(sink, closed):
    assert closed.wait(timeout=5)
    with pytest.raises(StoreError):
        sink.append_call(call(), ("explicit-secret",))


def test_concurrent_close_cannot_grant_a_cached_receipt(tmp_path):
    owner, sink = audit_sink(tmp_path)
    sink.append_call(call(), ("explicit-secret",))
    before = owner.path.read_bytes()
    closed = Event()
    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(close_then_signal, owner, closed)
        second = executor.submit(replay_after_close, sink, closed)
        first.result()
        second.result()
    assert owner.path.read_bytes() == before


def audit_sink(tmp_path):
    owner = journal(tmp_path)
    return owner, showmatch_audit.ShowmatchAuditSink(owner, lambda: 0)


def readonly_sink(owner):
    history = showmatch.read_showmatch_journal(owner.path)
    return showmatch_audit.ShowmatchAuditSink(history, lambda: 0)


@pytest.mark.parametrize(
    "field,value",
    [
        *product(
            ("decision_id", "physical_seat", "seat_space", "call"),
            (True, False, 1.0, 0.0, "private-input", None, -1, ...),
        ),
        ("extra", "private-input"),
        ("decision_id", 0),
        ("physical_seat", 3),
    ],
)
def test_strict_audit_envelope_readonly_and_retry(tmp_path, field, value):
    owner, sink = audit_sink(tmp_path)
    sink.append_call(call(), ("explicit-secret",))
    assert len(sink.read_calls("store-s1")) == 1
    raw = owner.journal.records[-1].model_dump(mode="json")
    first = owner.journal.records[0]
    owner.close()
    raw["payload"][field] = value
    if value is ...:
        del raw["payload"][field]
    bad = showmatch.create_showmatch_journal(tmp_path / "bad", first)
    showmatch.append_showmatch_batch(bad, 0, (showmatch.Record.model_validate(raw),))
    before = file_receipt(bad.path)
    reader = showmatch_audit.ShowmatchAuditSink(bad, lambda: 0)
    assert_safe_read(reader, "private-input")
    with pytest.raises(StoreError, match="审计记录无效") as caught:
        reader.append_call(call(), ("explicit-secret",))
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert "private-input" not in "".join(format_exception(caught.value))
    bad.close()
    restart = readonly_sink(bad)
    assert_safe_read(restart, "private-input")
    assert file_receipt(bad.path) == before
