import json

import pytest
from pydantic import ValidationError
from store_fixtures import EVENTS, call, event, finished_events, forfeited_events, game

from pkddz.engine import fold
from pkddz.store import (
    REDACTED,
    ExportContext,
    GameRecord,
    StoreError,
    append_events,
    append_llm_call,
    create_game,
    export_jsonl,
    open_database,
    read_events,
    read_game,
    transaction,
)
from pkddz.store.audit.export_jsonl import build_metadata


def context():
    agents = {
        str(seat): {
            "id": agent,
            "provider": "bot",
            "model_id": "offline",
            "params": {"style": "synthetic"},
        }
        for seat, agent in enumerate(("a", "b", "c"))
    }
    return ExportContext(agents=agents, exported_at="2026-11-28T01:00:00Z")


def test_metadata_uses_historical_created_event_and_exact_frozen_fields(database):
    created = event()
    append_events(database, "g", [created])
    metadata = build_metadata(database, "g", context())
    assert metadata == {
        "type": "meta",
        "game_id": "g",
        "track_id": "track",
        "dealset_id": "dealset",
        "rules_version": "r1",
        "rules_config": created["payload"]["rules_config"],
        "prompt_version": "v1",
        "agents": context().model_dump(mode="json")["agents"],
        "exported_at": "2026-11-28T01:00:00Z",
    }
    assert set(metadata["agents"]["0"]) == {"id", "provider", "model_id", "params"}


@pytest.mark.parametrize(
    "invalid",
    [
        "no-events",
        "wrong-first-event",
        "missing-field",
        "metadata-mismatch",
        "agent-mismatch",
    ],
)
def test_incomplete_or_inconsistent_audit_metadata_is_rejected(database, invalid):
    created = event()
    export_context = context()
    if invalid == "wrong-first-event":
        created["type"] = "TurnResumed"
    if invalid == "missing-field":
        created["payload"].pop("rules_version")
    if invalid == "metadata-mismatch":
        created["payload"]["deal_id"] = "wrong-deal"
    if invalid == "agent-mismatch":
        export_context.agents["0"] = export_context.agents["1"]
    if invalid != "no-events":
        append_events(database, "g", [created])
    with pytest.raises(StoreError):
        build_metadata(database, "g", export_context)


def test_export_context_rejects_missing_seat_and_naive_timestamp():
    data = context().model_dump(mode="json")
    data["agents"].pop("2")
    with pytest.raises(ValidationError):
        ExportContext.model_validate(data)
    data = context().model_dump(mode="json")
    data["exported_at"] = "2026-11-28T00:00:00"
    with pytest.raises(ValidationError):
        ExportContext.model_validate(data)


@pytest.mark.parametrize(
    "make_events", [finished_events, forfeited_events], ids=["normal-win", "forfeit"]
)
def test_export_wraps_complete_events_without_changing_canonical_wire_bytes(
    database,
    tmp_path,
    make_events,
):
    events = make_events()
    append_events(database, "g", events)
    append_llm_call(database, call(ts="2026-11-28T00:00:01Z"))
    path = tmp_path / "exports" / "track" / "g.jsonl"
    assert export_jsonl(database, "g", path, context()) == path
    records = read_lines(path)
    assert path.read_bytes().endswith(b"\n")
    assert records[0] == build_metadata(database, "g", context())
    assert {row["type"] for row in records} == {"meta", "event", "llm_call"}
    wrappers = [row for row in records if row["type"] == "event"]
    assert all(set(row) == {"type", "event"} for row in wrappers)
    decoded = [row["event"] for row in wrappers]
    assert decoded == events
    assert fold([EVENTS.validate_python(raw) for raw in decoded]).status in {
        "FINISHED",
        "FORFEITED",
    }
    assert canonical_event_bytes(decoded) == canonical_event_bytes(events)
    assert canonical_event_bytes(read_events(database, "g")) == canonical_event_bytes(
        events
    )
    assert records[-1] == {
        "type": "llm_call",
        "turn_id": 1,
        "seat": 0,
        "request": {"messages": [{"content": "synthetic"}], "call_marker": "call"},
        "response": {"text": "3333"},
        "usage": {"input_tokens": 123, "output_tokens": 12},
        "cost_usd": 0.001,
        "latency_ms": 321,
        "error": None,
    }


def canonical_event_bytes(events):
    return [
        EVENTS.validate_python(raw).model_dump_json().encode("utf-8") for raw in events
    ]


def read_lines(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_export_is_identical_after_reopen_and_orders_calls_by_ts_then_generated_id(
    database,
    tmp_path,
):
    append_events(database, "g", [event(), event(seq=1, ts="2026-11-28T00:00:02Z")])
    append_llm_call(database, call("last", ts="2026-11-28T00:00:03Z"))
    append_llm_call(database, call("z-first", ts="2026-11-28T00:00:02+00:00"))
    append_llm_call(database, call("a-second", ts="2026-11-28T00:00:02Z"))
    append_llm_call(database, call("middle", ts="2026-11-28T00:00:01Z"))
    first = export_jsonl(database, "g", tmp_path / "first.jsonl", context())
    database.close()
    reopened = open_database(tmp_path / "store.sqlite")
    try:
        second = export_jsonl(reopened, "g", tmp_path / "second.jsonl", context())
        assert first.read_bytes() == second.read_bytes()
        rows = read_lines(second)
        assert [row["type"] for row in rows] == [
            "meta",
            "event",
            "llm_call",
            "event",
            "llm_call",
            "llm_call",
            "llm_call",
        ]
        calls = [row for row in rows if row["type"] == "llm_call"]
        assert [row["request"]["call_marker"] for row in calls] == [
            "middle",
            "z-first",
            "a-second",
            "last",
        ]
    finally:
        reopened.close()


def test_every_record_kind_is_redacted_at_export_without_mutating_facts(
    database, tmp_path
):
    credential = "synthetic-export-private-value"
    created = event()
    created["payload"]["prompt_version"] = credential
    append_events(database, "g", [created])
    append_llm_call(
        database,
        call().model_copy(
            update={
                "request": {"value": credential},
                "response": {"value": "sk-synthetic-key"},
                "error": f"failure: {credential}",
            }
        ),
    )
    export_context = context()
    export_context.agents["0"].params["credential"] = credential
    path = export_jsonl(
        database, "g", tmp_path / "safe.jsonl", export_context, secrets=(credential,)
    )
    rows = read_lines(path)
    assert [row["type"] for row in rows] == ["meta", "event", "llm_call"]
    assert all(REDACTED in line for line in path.read_text().splitlines())
    assert credential not in path.read_text()
    assert "sk-synthetic-key" not in path.read_text()
    assert rows[0]["agents"]["0"]["params"]["credential"] == REDACTED
    assert rows[1]["event"]["payload"]["prompt_version"] == REDACTED
    assert rows[2]["request"] == {"value": REDACTED}
    assert rows[2]["response"] == {"value": REDACTED}
    assert rows[2]["error"] == f"failure: {REDACTED}"
    assert read_events(database, "g") == [created]


def test_export_never_includes_other_game_records(database, tmp_path):
    create_game(database, game("other"))
    append_events(database, "g", [event()])
    append_events(database, "other", [event(game_id="other")])
    append_llm_call(database, call("other-only", game_id="other"))
    path = export_jsonl(database, "g", tmp_path / "only-g.jsonl", context())
    assert [row["type"] for row in read_lines(path)] == ["meta", "event"]
    assert "other-only" not in path.read_text()
    assert "other" not in path.read_text()


@pytest.mark.parametrize("failure", ["no-events", "missing-call-ts"])
def test_export_validation_failure_preserves_existing_output(
    database, tmp_path, failure
):
    path = tmp_path / "existing.jsonl"
    path.write_text("original output\n", encoding="utf-8")
    if failure == "missing-call-ts":
        append_events(database, "g", [event()])
        append_llm_call(database, call())
        with database:
            database.execute("UPDATE llm_calls SET ts = NULL")
    with pytest.raises(StoreError):
        export_jsonl(database, "g", path, context())
    assert path.read_text(encoding="utf-8") == "original output\n"
    assert not list(tmp_path.glob(".pkddz-export-*"))


def test_export_rejects_uncommitted_facts(database, tmp_path):
    path = tmp_path / "uncommitted.jsonl"
    with pytest.raises(StoreError, match="未提交"), transaction(database):
        append_events(database, "g", [event()])
        export_jsonl(database, "g", path, context())
    assert not path.exists()
    assert read_events(database, "g") == []


def test_export_filesystem_failure_cleans_temporary_file_and_keeps_events(
    database, tmp_path
):
    append_events(database, "g", [event()])
    destination = tmp_path / "directory"
    destination.mkdir()
    with pytest.raises(IsADirectoryError):
        export_jsonl(database, "g", destination, context())
    assert destination.is_dir()
    assert not list(tmp_path.glob(".pkddz-export-*"))
    assert read_events(database, "g") == [event()]


def test_ordinary_task_identifiers_preserve_wire_and_accurate_export_snapshot(
    database,
    tmp_path,
):
    seats = {"0": "task-bot", "1": "task-farmer-one", "2": "task-farmer-two"}
    record = GameRecord(
        id="task-game",
        track_id="task-track",
        deal_id="task-deal",
        perm_idx=0,
        seat_map=seats,
    )
    raw = event(game_id=record.id)
    raw["payload"].update(deal_id=record.deal_id, seat_map=seats)
    original = EVENTS.validate_python(raw).model_dump_json().encode("utf-8")
    snapshot = ExportContext(
        agents={
            seat: {"id": agent, "provider": "bot", "model_id": "offline", "params": {}}
            for seat, agent in seats.items()
        },
        exported_at="2026-11-28T01:00:00Z",
    )
    create_game(database, record)
    append_events(database, record.id, [raw])
    assert read_game(database, record.id) == record
    assert read_events(database, record.id) == [raw]
    path = export_jsonl(database, record.id, tmp_path / "task-game.jsonl", snapshot)
    metadata, wrapper = read_lines(path)
    assert metadata["track_id"] == "task-track"
    assert metadata["agents"] == snapshot.model_dump(mode="json")["agents"]
    assert wrapper == {"type": "event", "event": raw}
    assert (
        EVENTS.validate_python(wrapper["event"]).model_dump_json().encode() == original
    )
