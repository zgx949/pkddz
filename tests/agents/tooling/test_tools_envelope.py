"""C1：真实重开拒绝非规范失败证据，同时保留合法无 ID 引擎输出。"""

from pathlib import Path

import pytest
from tests.agents.tooling.tool_repair_support import error_text
from tests.agents.tooling.tool_support import Accounts, Table

from pkddz.agents.tooling.tool_accounts import (
    restore_input_failures,
    validate_remaining,
)
from pkddz.agents.tooling.tools import PlayerTools
from pkddz.engine import (
    Budget,
    GameBoundaryError,
    GameEngine,
    Seat,
    ToolCall,
    ToolCalled,
    fold,
)
from pkddz.store import append_events, open_database, read_events


@pytest.fixture
def table(tmp_path):
    instance = Table(tmp_path / "envelope.db")
    yield instance
    instance.close()


def _facts(table):
    return read_events(table.connection, "game"), [
        tuple(row) for row in table.connection.execute("SELECT * FROM action_requests")
    ]


def _bytes(table):
    path = Path(table.connection.execute("PRAGMA database_list").fetchone()[2])
    wal = Path(f"{path}-wal")
    value = path.read_bytes()
    if wal.exists():
        value += wal.read_bytes()
    return value


def _append_failure(table, args):
    event = ToolCalled.model_validate(
        {
            **table.engine.state.events[-1].model_dump(mode="json"),
            "type": "ToolCalled",
            "seq": len(table.engine.state.events),
            "payload": {
                "turn_id": 1,
                "seat": 0,
                "tool": "submit_action",
                "args": args,
                "ok": False,
                "ms": 0,
            },
        }
    )
    updated = fold([*table.engine.state.events, event])
    append_events(table.connection, "game", [event.model_dump(mode="json")])
    table.engine.state = updated


def _reopen(table):
    path = Path(table.connection.execute("PRAGMA database_list").fetchone()[2])
    table.close()
    table.connection = open_database(path)
    ledger = Accounts(
        table.clock, Budget(time_left_ms=120000, queries_left=16, submits_left=1)
    )
    return GameEngine(table.connection, "game", ledger.context), ledger


@pytest.mark.parametrize(
    "args",
    [
        {"failure_kind": "input_validation", "request_id": "shape-only"},
        {
            "failure_kind": "input_validation",
            "request_id": "shape-only",
            "input": {},
            "player_extra": True,
        },
        {"failure_kind": "input_validation", "request_id": "shape-only", "input": None},
        {
            "failure_kind": "input_validation",
            "request_id": "shape-only",
            "input": "not-player-args",
        },
        {
            "failure_kind": "input_validation",
            "request_id": "shape-only",
            "input": {"request_id": "different-id"},
        },
        {
            "failure_kind": "input_validation",
            "request_id": "shape-only",
            "input": {"request_id": "sk-SyntheticNestedSecret"},
        },
        {"failure_kind": "input_validation", "request_id": None},
        {
            "failure_kind": "input_validation",
            "request_id": None,
            "input": None,
            "extra": None,
        },
        {"failure_kind": "input_validation", "request_id": "shape-only", "input": {}},
        {
            "failure_kind": "input_validation",
            "request_id": "shape-only",
            "input": {"request_id": None},
        },
        {
            "failure_kind": "input_validation",
            "request_id": "7",
            "input": {"request_id": 7},
        },
    ],
)
def test_noncanonical_persisted_envelope_rejects_real_reopen_safely(table, args):
    _append_failure(table, args)
    engine, ledger = _reopen(table)
    account = ledger.budget_for(engine.state)
    before = _facts(table), _bytes(table), account.snapshot()
    with pytest.raises(GameBoundaryError, match="封套结构不一致") as caught:
        PlayerTools(table.connection, engine, ledger.budget_for)
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    graph = error_text(caught.value)
    assert "shape-only" not in graph and "different-id" not in graph
    assert "sk-SyntheticNestedSecret" not in graph
    assert b"sk-SyntheticNestedSecret" not in _bytes(table)
    assert (_facts(table), _bytes(table), account.snapshot()) == before
    assert account.snapshot().queries_left == 16
    assert account.snapshot().submits_left == 1
    assert fold(engine.state.events) == engine.state


@pytest.mark.parametrize(
    "source",
    [
        None,
        "no mapping",
        [],
        17,
        {"request_id": "sk-SyntheticNoId"},
    ],
)
async def test_legal_no_id_engine_envelope_preserves_submit_count_and_can_continue(
    table, source
):
    await table.engine.record_input_failure(
        ToolCall(Seat.LANDLORD, "submit_action", source, ok=False, ms=0)
    )
    assert (
        read_events(table.connection, "game")[-1]["payload"]["args"]["request_id"]
        is None
    )
    engine, ledger = _reopen(table)
    tools = PlayerTools(table.connection, engine, ledger.budget_for)
    assert restore_input_failures(engine.state, table.connection) == set()
    account = tools.turn_budget()
    validate_remaining(engine.state, account.snapshot())
    with pytest.raises(GameBoundaryError, match="余额"):
        validate_remaining(
            engine.state, Budget(time_left_ms=120000, queries_left=16, submits_left=2)
        )
    assert account.snapshot().submits_left == 1
    assert b"sk-SyntheticNoId" not in _bytes(table)
    await tools.session(Seat.LANDLORD).dispatch("get_rules", {})
    assert account.snapshot().queries_left == 15
    assert account.snapshot().submits_left == 1
    assert fold(engine.state.events) == engine.state
