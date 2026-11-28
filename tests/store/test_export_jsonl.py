import pytest
from pydantic import ValidationError
from store_fixtures import event

from pkddz.store import StoreError, append_events
from pkddz.store.export_jsonl import ExportContext, build_metadata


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
