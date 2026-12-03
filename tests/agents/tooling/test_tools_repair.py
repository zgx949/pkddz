"""Q022 F1–F7 真实边界回归；原独立攻击材料和期望保持在独立目录。"""

import asyncio
from contextlib import suppress
from dataclasses import replace

import pytest
from tests.agents.tooling.tool_repair_support import (
    Bridge,
    MutableLifecycle,
    error_text,
    raw_storage,
)
from tests.agents.tooling.tool_repair_support import (
    control_operation as _control_operation,
)
from tests.agents.tooling.tool_support import Table

from pkddz.agents.tooling.tool_boundary import PlayerToolBoundary
from pkddz.agents.tooling.tools import PlayerTools, ToolInputError
from pkddz.engine import (
    CallOutcome,
    GameBoundaryError,
    GameEngine,
    GameStatus,
    Seat,
    ToolCall,
    ToolCalled,
    TurnBudget,
    fold,
)
from pkddz.store import read_action_request


@pytest.fixture
def table(tmp_path):
    instance = Table(tmp_path / "repair.db")
    yield instance
    instance.close()


async def test_admitted_schema_failure_is_recorded_charged_and_not_rule_illegal(table):
    account = table.tools.turn_budget()
    args = {"turn_id": 1, "request_id": "shape", "cards": "3", "emotion": "unknown"}
    with pytest.raises(ToolInputError):
        await table.sessions[0].dispatch("submit_action", args)
    assert account.snapshot().submits_left == 1
    assert table.engine.state.history == ()
    assert table.engine.state.events[-1].type == "ToolCalled"
    assert table.engine.state.events[-1].payload.ok is False
    assert len(account._calls) == 1
    assert next(iter(account._calls.values())).outcome is CallOutcome.PLAYER_FAILURE
    assert read_action_request(table.connection, "game", "shape") is None
    before = table.engine.state
    with pytest.raises(ToolInputError):
        await table.sessions[0].dispatch("submit_action", args)
    assert table.engine.state == before and account.snapshot().submits_left == 1
    rejected = await table.submit(0, "?", "rule-error")
    assert rejected["attempts_left"] == 1
    assert table.engine.state.status is GameStatus.PLAYING


@pytest.mark.parametrize(
    "name,args",
    [
        ("get_observation", {"api_key": "INDEPENDENT_SYNTHETIC_CREDENTIAL_NO_PREFIX"}),
        (
            "submit_action",
            {
                "turn_id": 1,
                "request_id": "bad",
                "cards": "3",
                "emotion": "sk-IndependentSyntheticOnly",
            },
        ),
    ],
)
async def test_rejected_inputs_leave_no_secret_in_exception_graph_sqlite_or_wal(
    table, name, args
):
    synthetic = args.get("api_key", args.get("emotion"))
    original = dict(args)
    with pytest.raises(ToolInputError) as caught:
        await table.sessions[0].dispatch(name, args)
    assert args == original
    assert synthetic not in error_text(caught.value)
    assert synthetic.encode() not in raw_storage(table)
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert table.engine.state.events[-1].payload.ok is False


async def test_explicit_secrets_protect_unknown_exception_whole_graph(tmp_path):
    synthetic = "EXPLICIT_SYNTHETIC_CREDENTIAL"

    def fail(_text):
        try:
            raise ValueError(synthetic)
        except ValueError as cause:
            error = OSError(f"failed: {synthetic}")
            error.add_note(synthetic)
            raise error from cause

    instance = Table(
        tmp_path / "synthetic.db", content_filter=fail, secrets=(synthetic,)
    )
    try:
        with pytest.raises(OSError) as caught:
            await instance.sessions[0].dispatch(
                "submit_action",
                {
                    "turn_id": 1,
                    "request_id": "unknown-synthetic",
                    "cards": "3",
                    "taunt": "safe",
                },
            )
        assert synthetic not in error_text(caught.value)
        assert synthetic.encode() not in raw_storage(instance)
    finally:
        instance.close()


async def test_sensitive_structural_id_is_rejected_before_events_scalar_or_budget(
    table,
):
    synthetic = "sk-IndependentRequestOnly"
    before = table.engine.state
    with pytest.raises(ToolInputError) as caught:
        await table.submit(0, "3", synthetic)
    assert synthetic not in error_text(caught.value)
    assert table.engine.state == before
    assert table.tools.turn_budget().snapshot().submits_left == 2
    assert read_action_request(table.connection, "game", synthetic) is None
    assert synthetic.encode() not in raw_storage(table)
    normal = await table.submit(0, "3", "normal-id")
    assert await table.submit(0, "?", "normal-id") == {**normal, "duplicate": True}


def test_runtime_claim_real_connection_and_budget_witness(table, tmp_path):
    table.engine.claim_runtime(table.tools)
    with pytest.raises(GameBoundaryError):
        PlayerTools(table.connection, table.engine, table.accounts.budget_for)
    other = Table(tmp_path / "identical.db")
    try:
        with pytest.raises(GameBoundaryError):
            PlayerTools(other.connection, table.engine, table.accounts.budget_for)
    finally:
        other.close()
    wrong = TurnBudget(table.clock)
    assert wrong.snapshot() == table.tools.turn_budget().snapshot()
    engine = GameEngine(table.connection, "game", table.accounts.context)

    def wrong_provider(_state):
        return wrong

    with pytest.raises(GameBoundaryError, match="身份见证"):
        PlayerTools(table.connection, engine, wrong_provider)


def test_missing_witness_fails_closed_but_closed_context_does_not_create_account(table):
    samples = []

    def legacy(state):
        samples.append(state)
        return replace(table.accounts.context(state), account=None)

    engine = GameEngine(table.connection, "game", legacy)
    for event_count in (1, 2):
        assert (
            engine.context_account(fold(table.engine.state.events[:event_count]))
            is None
        )
    assert samples == []
    with pytest.raises(GameBoundaryError, match="身份见证"):
        PlayerTools(table.connection, engine, table.accounts.budget_for)
    with pytest.raises(GameBoundaryError):
        replace(table.accounts.context(table.engine.state), account=object())


@pytest.mark.parametrize("name", ["prepare", "dispatch", "fault", "suspend", "resume"])
async def test_old_bridge_has_no_effect_after_same_turn_account_replacement(
    table, name
):
    bridge = Bridge(table)
    table.accounts.accounts[1] = TurnBudget(table.clock)
    before = table.engine.state
    with suppress(GameBoundaryError):
        await _control_operation(bridge.boundary, name)
    assert table.engine.state == before


@pytest.mark.parametrize(
    "field", ["game_id", "seat", "turn_id", "engine", "connection", "lock", "budget"]
)
@pytest.mark.parametrize("name", ["prepare", "dispatch", "fault", "suspend", "resume"])
async def test_lifecycle_binding_is_checked_before_every_action(table, field, name):
    controller = MutableLifecycle(table, Seat.LANDLORD)
    boundary = PlayerToolBoundary(
        table.sessions[0], table.tools.turn_budget(), controller
    )
    controller.current_binding = replace(
        controller.binding, **{field: _wrong_value(field)}
    )
    before = table.engine.state
    with pytest.raises(GameBoundaryError):
        await _control_operation(boundary, name)
    assert table.engine.state == before


def _wrong_value(field):
    if field in ("seat", "turn_id"):
        return 2
    if field == "game_id":
        return "wrong-game"
    return object()


async def test_same_task_reentry_never_grants_child_task_lock_ownership(table):
    async with table.tools.acquire_lock(), table.tools.acquire_lock():
        child = asyncio.create_task(table.sessions[0].dispatch("get_rules", {}))
        await asyncio.sleep(0)
        assert not child.done()
    assert (await child)["rules_version"] == "r1"
    assert table.tools.turn_budget().snapshot().queries_left == 15
    assert not table.tools.lock.locked()


async def test_mixed_native_and_standalone_calls_serialize_the_entire_settlement(table):
    bridge = Bridge(table)
    operations = [bridge.execute("get_rules", {}) for _ in range(8)]
    operations.extend(table.sessions[0].dispatch("get_rules", {}) for _ in range(8))
    results = await asyncio.gather(*operations, return_exceptions=True)
    assert not any(isinstance(result, BaseException) for result in results)
    assert bridge.runtime.budget.snapshot().queries_left == 0
    assert (
        sum(isinstance(event, ToolCalled) for event in table.engine.state.events) == 16
    )


async def test_t20_known_submit_shape_failure_stays_correctable_and_cached(table):
    bridge = Bridge(table)
    args = {"turn_id": 1, "request_id": "known", "cards": "3", "emotion": "invalid"}
    result = await bridge.execute("submit_action", args)
    assert result.outcome is CallOutcome.PLAYER_FAILURE
    assert result.response["error"] == "INVALID_TOOL_ARGUMENTS"
    assert not result.accepted and not result.terminal
    before = table.engine.state
    assert (await bridge.execute("submit_action", args)).response == result.response
    assert table.engine.state == before
    assert bridge.runtime.budget.snapshot().submits_left == 1
    assert (
        await bridge.execute("submit_action", {"cards": "3", "request_id": "new"})
    ).accepted
    assert bridge.runtime.budget.snapshot().submits_left == 0


@pytest.mark.parametrize(
    "seat,tool,is_ok",
    [(1, "submit_action", False), (0, "get_rules", False), (0, "submit_action", True)],
)
async def test_input_failure_engine_entry_rejects_invalid_facts_atomically(
    table, seat, tool, is_ok
):
    before = table.engine.state
    with pytest.raises(GameBoundaryError):
        await table.engine.record_input_failure(
            ToolCall(Seat(seat), tool, {}, is_ok, 0)
        )
    assert table.engine.state == before


async def test_input_failure_engine_entry_forfeits_only_with_trusted_fault(table):
    table.accounts.fault = "timeout"
    await table.engine.record_input_failure(
        ToolCall(Seat.LANDLORD, "submit_action", {}, ok=False, ms=0)
    )
    assert [event.type for event in table.engine.state.events[-2:]] == [
        "ToolCalled",
        "GameForfeited",
    ]
    assert read_action_request(table.connection, "game", "any") is None
