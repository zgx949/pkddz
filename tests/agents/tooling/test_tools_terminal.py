"""Q022 R1/R2：权威失败封套、真实重开和已结算逻辑 ID 的稳定重放。"""

from pathlib import Path

import pytest
from tests.agents.tooling.tool_repair_support import Bridge, error_text, raw_storage
from tests.agents.tooling.tool_support import Accounts, Table

from pkddz.agents.tooling.tool_accounts import restore_input_failures
from pkddz.agents.tooling.tool_input import KnownInputFailureError
from pkddz.agents.tooling.tools import PlayerTools, ToolInputError
from pkddz.engine import (
    ActionPlayed,
    ActionRejected,
    CallOutcome,
    GameBoundaryError,
    GameEngine,
    GameStatus,
    Seat,
    ToolCall,
    ToolCalled,
    fold,
)
from pkddz.store import ActionRequest, append_events, open_database, read_action_request


@pytest.fixture
def table(tmp_path):
    instance = Table(tmp_path / "terminal.db")
    yield instance
    instance.close()


def _args(request_id="known-input", **changes):
    return {"turn_id": 1, "request_id": request_id, "cards": "3", **changes}


def _calls(table):
    return [
        event for event in table.engine.state.events if isinstance(event, ToolCalled)
    ]


def _facts(table):
    return (
        table.engine.state,
        [
            tuple(row)
            for row in table.connection.execute("SELECT * FROM action_requests")
        ],
    )


def _database_bytes(table):
    path = Path(table.connection.execute("PRAGMA database_list").fetchone()[2])
    wal = Path(f"{path}-wal")
    result = path.read_bytes()
    if wal.exists():
        result += wal.read_bytes()
    return result


def _reopen(table):
    path = Path(table.connection.execute("PRAGMA database_list").fetchone()[2])
    initial = None
    if table.engine.state.turn_open:
        initial = table.tools.turn_budget().snapshot()
    table.close()
    table.connection = open_database(path)
    table.accounts = Accounts(table.clock, initial)
    table.engine = GameEngine(table.connection, "game", table.accounts.context)
    table.tools = PlayerTools(table.connection, table.engine, table.accounts.budget_for)
    table.sessions = tuple(table.tools.session(seat) for seat in Seat)
    if table.engine.state.status == GameStatus.SUSPENDED:
        table.tools.turn_budget().suspend()


async def _failure(table, **changes):
    args = _args(**changes)
    with pytest.raises(KnownInputFailureError) as error:
        await table.sessions[0].dispatch("submit_action", args)
    assert "sk-" not in error_text(error.value)
    assert table.tools.turn_budget().snapshot().submits_left == 1
    return args


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("emotion", "invalid"),
        ("reason", "sk-SyntheticReason"),
        ("cards", "sk-SyntheticCards"),
    ],
)
async def test_authoritative_envelope_survives_redaction_and_real_reopen(
    table, field, value
):
    raw = await _failure(table, **{field: value})
    payload = _calls(table)[0].payload
    envelope = payload.model_dump(mode="json")["args"]
    assert set(envelope) == {"failure_kind", "request_id", "input"}
    assert envelope["failure_kind"] == "input_validation"
    assert envelope["request_id"] == raw["request_id"]
    assert raw[field] == value
    if value.startswith("sk-"):
        assert envelope["input"][field] == "[REDACTED]"
        assert value.encode() not in raw_storage(table)
    assert read_action_request(table.connection, "game", raw["request_id"]) is None
    _reopen(table)
    account = table.tools.turn_budget()
    assert account.snapshot().queries_left == 16
    assert account.snapshot().submits_left == 1
    before = _facts(table), account.snapshot()
    result = await Bridge(table).execute("submit_action", _args(turn_id=0))
    assert result.outcome == CallOutcome.PLAYER_FAILURE
    assert result.response["error"] == "INVALID_TOOL_ARGUMENTS"
    assert not result.accepted and not result.terminal
    assert (_facts(table), account.snapshot()) == before
    assert len(_calls(table)) == 1
    corrected = await table.submit(0, "3", "new-correction")
    assert corrected["ok"] is True
    assert account.snapshot().submits_left == 0
    assert fold(table.engine.state.events) == table.engine.state


async def test_player_classification_keys_remain_nested_and_normal_submit_never_marks(
    table,
):
    await _failure(
        table, failure_kind="pretend_success", input={"failure_kind": "other"}
    )
    envelope = _calls(table)[0].payload.model_dump(mode="json")["args"]
    assert envelope["failure_kind"] == "input_validation"
    assert envelope["input"]["failure_kind"] == "pretend_success"
    assert envelope["input"]["input"] == {"failure_kind": "other"}
    await table.submit(0, "3", "normal")
    normal = _calls(table)[1].payload.model_dump(mode="json")["args"]
    assert set(normal) == {
        "turn_id",
        "request_id",
        "cards",
        "taunt",
        "emotion",
        "reason",
    }
    assert restore_input_failures(table.engine.state, table.connection) == {
        (Seat.LANDLORD, "known-input")
    }


@pytest.mark.parametrize("request_id", [None, "", 7, "x" * 65, "sk-SyntheticID"])
async def test_engine_failure_envelope_only_carries_safe_nonempty_bounded_id(
    table, request_id
):
    await table.engine.record_input_failure(
        ToolCall(Seat.LANDLORD, "submit_action", _args(request_id), ok=False, ms=0)
    )
    envelope = _calls(table)[0].payload.model_dump(mode="json")["args"]
    assert envelope["request_id"] is None
    assert restore_input_failures(table.engine.state, table.connection) == set()
    assert not table.connection.execute("SELECT * FROM action_requests").fetchall()
    assert b"sk-SyntheticID" not in raw_storage(table)


@pytest.mark.parametrize("request_id", [None, "", 7, "x" * 65])
async def test_missing_identity_failure_is_still_counted_when_rebinding(
    table, request_id
):
    with pytest.raises(ToolInputError):
        await table.sessions[0].dispatch(
            "submit_action", _args(request_id, emotion="invalid")
        )
    assert table.tools.turn_budget().snapshot().submits_left == 1
    _reopen(table)
    assert table.tools.turn_budget().snapshot().submits_left == 1
    assert restore_input_failures(table.engine.state, table.connection) == set()


def _append_generic_failure(table, args):
    state = table.engine.state
    event = ToolCalled.model_validate(
        {
            **state.events[-1].model_dump(mode="json"),
            "type": "ToolCalled",
            "seq": len(state.events),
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
    updated = fold([*state.events, event])
    append_events(table.connection, "game", [event.model_dump(mode="json")])
    table.engine.state = updated


@pytest.mark.parametrize(
    "args",
    [
        _args(emotion="invalid"),
        {"request_id": "known-input", "input": _args(emotion="invalid")},
        {"failure_kind": "rule_rejection", "request_id": "known-input"},
    ],
)
def test_generic_false_event_is_never_guessed_to_be_input_failure(table, args):
    _append_generic_failure(table, args)
    assert restore_input_failures(table.engine.state, table.connection) == set()
    assert not table.connection.execute("SELECT * FROM action_requests").fetchall()


@pytest.mark.parametrize("cards", ["3", "?"])
async def test_contradictory_business_cache_and_action_fail_closed(table, cards):
    await _failure(table, emotion="invalid")
    # A separate trusted producer violates the terminal contract deliberately.
    await table.engine.submit(Seat.LANDLORD, 1, "known-input", cards)
    before = _facts(table)
    with pytest.raises(GameBoundaryError, match="矛盾"):
        restore_input_failures(table.engine.state, table.connection)
    assert _facts(table) == before


@pytest.mark.parametrize("cards", ["3", "?"])
async def test_action_alone_without_business_cache_also_conflicts(
    table, tmp_path, cards
):
    await _failure(table, emotion="invalid")
    await table.engine.submit(Seat.LANDLORD, 1, "known-input", cards)
    other = Table(tmp_path / "action-only.db")
    try:
        events = table.engine.state.events[len(other.engine.state.events) :]
        append_events(
            other.connection, "game", [e.model_dump(mode="json") for e in events]
        )
        other.engine.state = fold(table.engine.state.events)
        assert read_action_request(other.connection, "game", "known-input") is None
        actions = [e for e in events if isinstance(e, (ActionPlayed, ActionRejected))]
        assert len(actions) == 1 and actions[0].payload.request_id == "known-input"
        with pytest.raises(GameBoundaryError, match="矛盾"):
            restore_input_failures(other.engine.state, other.connection)
    finally:
        other.close()


async def test_cache_alone_without_action_also_conflicts(table):
    await _failure(table, emotion="invalid")
    append_events(
        table.connection,
        "game",
        [],
        request=ActionRequest(
            request_id="known-input",
            response={"ok": False, "message": "synthetic conflict"},
        ),
    )
    assert not any(
        isinstance(e, (ActionPlayed, ActionRejected)) for e in table.engine.state.events
    )
    with pytest.raises(GameBoundaryError, match="矛盾"):
        restore_input_failures(table.engine.state, table.connection)


@pytest.mark.parametrize("turn", [None, "invalid", -1, 0, 999])
@pytest.mark.parametrize("reopened", [False, True])
async def test_known_owner_id_replay_does_not_revalidate_turn_or_other_shape(
    table, turn, reopened
):
    await _failure(table, emotion="invalid")
    if reopened:
        _reopen(table)
    bridge = Bridge(table)
    before = _facts(table), table.tools.turn_budget().snapshot()
    args = _args(turn_id=turn, extra="also invalid")
    if turn is None:
        args.pop("turn_id")
    result = await bridge.execute("submit_action", args)
    assert result.outcome == CallOutcome.PLAYER_FAILURE
    assert result.response["error"] == "INVALID_TOOL_ARGUMENTS"
    with pytest.raises(KnownInputFailureError):
        await table.sessions[0].dispatch("submit_action", args)
    assert (_facts(table), table.tools.turn_budget().snapshot()) == before


@pytest.mark.parametrize("turn", [None, "invalid", -1])
@pytest.mark.parametrize("reopened", [False, True])
async def test_safe_id_on_initial_invalid_turn_schema_is_also_terminal(
    table, turn, reopened
):
    await _failure(table, turn_id=turn)
    if reopened:
        _reopen(table)
    account = table.tools.turn_budget()
    before = _facts(table), account.snapshot()
    with pytest.raises(KnownInputFailureError):
        await table.sessions[0].dispatch("submit_action", _args())
    result = await Bridge(table).execute("submit_action", _args())
    assert result.response["error"] == "INVALID_TOOL_ARGUMENTS"
    assert (_facts(table), account.snapshot()) == before


@pytest.mark.parametrize("turn", [None, "invalid", -1, 0, 999])
async def test_normal_persistent_owner_cache_keeps_priority_over_invalid_turn(
    table, turn
):
    first = await table.submit(0, "3", "ordinary-owner")
    before = _facts(table)
    balances = {
        turn: budget.snapshot() for turn, budget in table.accounts.accounts.items()
    }
    args = _args("ordinary-owner", turn_id=turn, emotion="invalid")
    if turn is None:
        args.pop("turn_id")
    replay = await table.sessions[0].dispatch("submit_action", args)
    wrong = await table.sessions[1].dispatch("submit_action", args)
    assert replay == {**first, "duplicate": True}
    assert wrong["reason_code"] == "NOT_YOUR_TURN"
    assert "duplicate" not in wrong and "move" not in wrong
    assert _facts(table) == before
    assert {
        turn: budget.snapshot() for turn, budget in table.accounts.accounts.items()
    } == balances


async def _advance(table, bridge, phase):
    if phase == "suspended":
        await bridge.runner.pause("synthetic terminal replay")
    elif phase == "forfeited":
        table.accounts.fault = "timeout"
        await table.engine.submit(Seat.LANDLORD, 1, "fault-end", "3")
        table.accounts.fault = None
    elif phase == "finished":
        for rank in "34567":
            result = await table.submit(0, rank * 4)
            if not result["game_over"]:
                await table.submit(1, "PASS")
                await table.submit(2, "PASS")


@pytest.mark.parametrize("phase", ["playing", "suspended", "forfeited", "finished"])
async def test_known_terminal_replay_before_live_preflight_and_after_reopen(
    table, phase
):
    bridge = Bridge(table)
    first = await bridge.execute("submit_action", _args(emotion="invalid"))
    assert first.outcome == CallOutcome.PLAYER_FAILURE
    await _advance(table, bridge, phase)
    before = _facts(table), bridge.runtime.budget.snapshot()
    replay = await bridge.execute("submit_action", _args(turn_id=0))
    assert replay == first
    with pytest.raises(KnownInputFailureError):
        await table.sessions[0].dispatch("submit_action", _args(turn_id=0))
    with pytest.raises(GameBoundaryError, match="不属于"):
        await table.sessions[1].dispatch("submit_action", _args(turn_id=0))
    assert (_facts(table), bridge.runtime.budget.snapshot()) == before
    _reopen(table)
    before = _facts(table), _database_bytes(table)
    with pytest.raises(KnownInputFailureError):
        await table.sessions[0].dispatch("submit_action", _args(turn_id=0))
    with pytest.raises(GameBoundaryError, match="不属于"):
        await table.sessions[2].dispatch("submit_action", _args(turn_id=0))
    assert (_facts(table), _database_bytes(table)) == before
    assert fold(table.engine.state.events) == table.engine.state
