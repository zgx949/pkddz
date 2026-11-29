"""S1 原子 sidecar 容器的真实文件身份、锁、损坏和故障测试。"""

import os
from concurrent.futures import ThreadPoolExecutor

import pytest

from pkddz.store import showmatch

STAMP = "2026-11-29T00:00:00Z"


def record(seq=0, *, game_id="store-s1", kind=None, payload=None):
    if kind is None:
        kind = "ShowmatchCreated"
        if seq:
            kind = "ShowmatchStopped"
    if payload is None:
        payload = {"synthetic_container": True}
    return showmatch.Record.model_validate(
        {
            "game_id": game_id,
            "seq": seq,
            "type": kind,
            "ts": STAMP,
            "game_clock_ms": 0,
            "payload": payload,
        }
    )


def journal(tmp_path):
    return showmatch.create_showmatch_journal(tmp_path / "journal.json", record())


def cached_record(seq=1):
    args = {"decision_id": 1, "request_id": "stable", "action": "call"}
    response = {
        "ok": True,
        "decision_id": 1,
        "accepted_action": "call",
        "error_code": None,
        "attempts_left": 1,
        "phase_complete": True,
    }
    tool = record(
        seq,
        kind="BidToolCalled",
        payload={
            "decision_id": 1,
            "physical_seat": 0,
            "tool": "submit_bid",
            "args": args,
            "ok": True,
            "ms": 0,
            "response": response,
        },
    )
    cache = showmatch.RequestCache(
        physical_seat=0,
        request_id="stable",
        input_digest=showmatch.digest(args),
        response=showmatch.freeze_json(response),
        record_seq=seq,
    )
    return tool, cache


def test_atomic_versioned_journal_and_independent_frozen_outputs(tmp_path):
    owner = journal(tmp_path)
    tool, cache = cached_record()
    updated = showmatch.append_showmatch_batch(owner, 0, (tool,), (cache,))
    assert updated == showmatch.read_showmatch_journal(owner.path)
    assert owner.path.stat().st_nlink == 1
    assert owner.path.stat().st_mode & 0o777 == 0o600
    with pytest.raises(TypeError):
        updated.records[0].payload["new"] = 1
    copy = updated.model_dump(mode="json")
    copy["records"][0]["payload"]["changed"] = 1
    assert "changed" not in updated.records[0].payload
    owner.close()
    before = owner.path.read_bytes()
    assert showmatch.read_showmatch_journal(owner.path) == updated
    assert owner.path.read_bytes() == before
    with pytest.raises(OSError):
        journal(tmp_path)


@pytest.mark.parametrize(
    "change",
    [
        {"seq": True},
        {"seq": -1},
        {"game_clock_ms": False},
        {"game_clock_ms": float("inf")},
        {"payload": {"bad": float("nan")}},
        {"extra": 1},
        {"ts": "2026-11-29"},
        {"payload": []},
    ],
)
def test_strict_envelope_rejects_bad_input(change):
    with pytest.raises(ValueError):
        showmatch.Record.model_validate(
            dict(record().model_dump(mode="json"), **change)
        )


@pytest.mark.parametrize("change", [{"seq": 2}, {"game_id": "other"}])
def test_bad_batch_keeps_prior_facts_and_closes(tmp_path, change):
    owner = journal(tmp_path)
    before = owner.path.read_bytes()
    bad = showmatch.Record.model_validate(
        dict(record(1).model_dump(mode="json"), **change)
    )
    with pytest.raises(ValueError):
        showmatch.append_showmatch_batch(owner, 0, (bad,))
    assert owner.path.read_bytes() == before
    with pytest.raises(ValueError):
        showmatch.append_showmatch_batch(owner, 0, (record(1),))


@pytest.mark.parametrize(
    "field", ["physical_seat", "request_id", "input_digest", "response", "record_seq"]
)
def test_cache_must_match_first_fact(tmp_path, field):
    owner = journal(tmp_path)
    tool, cache = cached_record()
    raw = cache.model_dump(mode="json")
    changes = {
        "physical_seat": 1,
        "request_id": "other",
        "input_digest": "f" * 64,
        "response": {"ok": False},
        "record_seq": 0,
    }
    raw[field] = changes[field]
    before = owner.path.read_bytes()
    with pytest.raises(ValueError):
        showmatch.append_showmatch_batch(
            owner, 0, (tool,), (showmatch.RequestCache.model_validate(raw),)
        )
    assert owner.path.read_bytes() == before


def test_cache_cross_seat_reuse_and_omission_rejected(tmp_path):
    owner = journal(tmp_path)
    tool, cache = cached_record()
    showmatch.append_showmatch_batch(owner, 0, (tool,), (cache,))
    other, same = cached_record(2)
    with pytest.raises(ValueError):
        showmatch.append_showmatch_batch(owner, 1, (other,), (same,))
    with pytest.raises(ValueError):
        showmatch.Journal(records=(record(), tool))


@pytest.mark.parametrize(
    "damage", ["truncated", "duplicate_key", "extra", "capability", "seq"]
)
def test_read_corruption_is_readonly_no_repair(tmp_path, damage):
    owner = journal(tmp_path)
    owner.close()
    raw = owner.path.read_text()
    if damage == "truncated":
        raw = raw[:-1]
    elif damage == "duplicate_key":
        raw = raw.replace('"request_cache":[]', '"request_cache":[],"request_cache":[]')
    else:
        raw = corrupt_json(raw, damage)
    owner.path.write_text(raw)
    with pytest.raises(ValueError):
        showmatch.read_showmatch_journal(owner.path)
    assert owner.path.read_text() == raw


def corrupt_json(text, damage):
    import_value = showmatch.Journal.model_validate_json(text).model_dump(mode="json")
    if damage == "extra":
        import_value["unexpected"] = True
    elif damage == "capability":
        import_value["capabilities"] = [
            {"token_hash": "0" * 64, "physical_seat": 0, "expires_at": STAMP}
        ]
    else:
        import_value["records"][0]["seq"] = 1
    return showmatch.canonical_json(import_value)


def test_nofollow_parents_file_and_single_link(tmp_path):
    owner = journal(tmp_path)
    owner.close()
    linked = tmp_path / "linked"
    linked.symlink_to(owner.path)
    with pytest.raises(OSError):
        showmatch.read_showmatch_journal(linked)
    os.link(owner.path, tmp_path / "hard")
    with pytest.raises(ValueError):
        showmatch.read_showmatch_journal(owner.path)
    alias = tmp_path / "alias"
    alias.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(OSError):
        showmatch.read_showmatch_journal(alias / "journal.json")


@pytest.mark.parametrize("target", ["lock", "journal", "directory"])
def test_replaced_identity_closes_original_owner(tmp_path, target):
    folder = tmp_path / "private"
    folder.mkdir()
    owner = journal(folder)
    before = owner.path.read_bytes()
    if target == "directory":
        folder.rename(tmp_path / "original")
        folder.mkdir()
    else:
        path = owner.path
        if target == "lock":
            path = folder / "journal.json.lock"
        path.rename(path.with_suffix(".old"))
        path.write_bytes(before)
    with pytest.raises((ValueError, OSError)):
        showmatch.append_showmatch_batch(owner, 0, (record(1),))


def fail_io(*_args, **_kwargs):
    raise OSError("injected atomic IO failure")


@pytest.mark.parametrize("operation", ["replace", "fsync_file", "fsync_directory"])
def test_atomic_failure_never_returns_success_and_keeps_old_prefix(
    tmp_path, monkeypatch, operation
):
    owner = journal(tmp_path)
    original_fsync = showmatch.os.fsync
    old = owner.path.read_bytes()
    calls = []

    def fsync(fd):
        calls.append(fd)
        target = 1
        if operation == "fsync_directory":
            target = 2
        if len(calls) == target:
            fail_io()
        original_fsync(fd)

    if operation == "replace":
        monkeypatch.setattr(showmatch.os, "replace", fail_io)
    else:
        monkeypatch.setattr(showmatch.os, "fsync", fsync)
    with pytest.raises(OSError):
        showmatch.append_showmatch_batch(owner, 0, (record(1),))
    persisted = showmatch.read_showmatch_journal(owner.path)
    assert persisted.records[0] == record()
    if operation != "fsync_directory":
        assert owner.path.read_bytes() == old
    with pytest.raises(ValueError):
        showmatch.append_showmatch_batch(owner, len(persisted.records) - 1, ())


def append_one(owner):
    try:
        showmatch.append_showmatch_batch(owner, 0, (record(1),))
    except ValueError:
        return "rejected"
    return "committed"


def test_concurrent_cas_single_writer_and_restart_readonly(tmp_path):
    owner = journal(tmp_path)
    with pytest.raises(OSError):
        journal(tmp_path)
    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(append_one, (owner, owner)))
    assert sorted(outcomes) == ["committed", "rejected"]
    assert len(showmatch.read_showmatch_journal(owner.path).records) == 2
    assert list(tmp_path.glob("*.tmp")) == []


def file_receipt(path):
    info = path.stat()
    return path.read_bytes(), info.st_ino, info.st_mtime_ns


def test_owner_validation_is_readonly_and_live(tmp_path, monkeypatch):
    owner = journal(tmp_path)
    before = file_receipt(owner.path)
    monkeypatch.setattr(showmatch.os, "replace", fail_io)
    monkeypatch.setattr(showmatch.os, "fsync", fail_io)
    assert owner.validate() == owner.journal
    assert owner.validate() == owner.journal
    assert file_receipt(owner.path) == before
    owner.close()
    with pytest.raises(ValueError):
        owner.validate()


def test_readonly_corrupt_container_has_static_error_chain(tmp_path):
    owner = journal(tmp_path)
    owner.close()
    private = f"Bearer {tmp_path.name}"
    owner.path.write_text(private)
    before = file_receipt(owner.path)
    with pytest.raises(ValueError) as caught:
        showmatch.read_showmatch_journal(owner.path)
    assert private not in str(caught.value)
    assert caught.value.__suppress_context__
    assert file_receipt(owner.path) == before
