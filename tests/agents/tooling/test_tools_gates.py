"""独立材料审计 §5 必补门槛：真实事务、非 owner 锁和关闭态见证。"""

import asyncio
import sqlite3

import pytest
from tests.agents.tooling.tool_repair_support import Bridge
from tests.agents.tooling.tool_support import Accounts, Table, transition

from pkddz.agents.tooling.tools import PlayerTools, ToolInputError
from pkddz.engine import (
    GameBoundaryError,
    GameEngine,
    Seat,
    ToolCall,
    TurnBudget,
    TurnSuspended,
    fold,
)


@pytest.fixture
def table(tmp_path):
    instance = Table(tmp_path / "gates.db")
    yield instance
    instance.close()


async def test_failed_input_record_transaction_rolls_back_then_safe_retry(table):
    account = table.tools.turn_budget()
    args = {
        "turn_id": 1,
        "request_id": "rollback-input",
        "cards": "3",
        "emotion": "invalid",
    }
    table.connection.execute(
        "CREATE TEMP TRIGGER fail_input BEFORE INSERT ON events "
        "WHEN NEW.type='ToolCalled' BEGIN "
        "SELECT RAISE(ABORT, 'synthetic-rollback-input'); END"
    )
    before = table.engine.state
    with pytest.raises(sqlite3.IntegrityError):
        await table.sessions[0].dispatch("submit_action", args)
    assert table.engine.state == before
    assert account.snapshot().submits_left == 2
    table.connection.execute("DROP TRIGGER fail_input")
    with pytest.raises(ToolInputError):
        await table.sessions[0].dispatch("submit_action", args)
    assert account.snapshot().submits_left == 1
    assert [
        event.type for event in table.engine.state.events[len(before.events) :]
    ] == ["ToolCalled"]


async def test_wrong_construction_never_poison_claim(table, tmp_path):
    engine = GameEngine(table.connection, "game", table.accounts.context)
    other = Table(tmp_path / "other.db")
    try:
        with pytest.raises(GameBoundaryError):
            PlayerTools(other.connection, engine, table.accounts.budget_for)
        wrong = TurnBudget(table.clock)

        def wrong_provider(_state):
            return wrong

        with pytest.raises(GameBoundaryError):
            PlayerTools(table.connection, engine, wrong_provider)
        with pytest.raises(GameBoundaryError):
            engine.claim_runtime(None)
        good = PlayerTools(table.connection, engine, table.accounts.budget_for)
        engine.claim_runtime(good)
        with pytest.raises(GameBoundaryError):
            engine.claim_runtime(object())
        await good.session(Seat.LANDLORD).dispatch("get_rules", {})
        assert table.accounts.accounts[1].snapshot().queries_left == 15
    finally:
        other.close()


async def test_cancelling_waiter_and_wrong_task_release_keep_owner_lock(table):
    async def wrong_release():
        with pytest.raises(GameBoundaryError):
            table.tools._release()

    async with table.tools.acquire_lock():
        child = asyncio.create_task(table.sessions[0].dispatch("get_rules", {}))
        await asyncio.sleep(0)
        child.cancel()
        with pytest.raises(asyncio.CancelledError):
            await child
        await asyncio.create_task(wrong_release())
        assert table.tools.lock.locked()
    assert not table.tools.lock.locked()
    with pytest.raises(ValueError, match="synthetic"):
        async with table.tools.acquire_lock():
            raise ValueError("synthetic scope exit")
    assert not table.tools.lock.locked()
    await table.sessions[0].dispatch("get_rules", {})
    assert table.tools.turn_budget().snapshot().queries_left == 15


@pytest.mark.parametrize("status", ["between", "finished", "forfeited"])
async def test_closed_context_states_never_invoke_snapshot_or_build_accounts(
    table, status
):
    if status == "forfeited":
        await table.submit(0, "?", "bad-first")
        await table.submit(0, "?", "bad-second")
    elif status == "finished":
        for rank in "34567":
            await _bomb_round(table, rank)
    else:
        await table.submit(0, "3")
    target = table.engine.state
    if status == "between":
        target = fold(target.events[:-1])
    samples = []
    ledger = Accounts(table.clock)

    def snapshot(state):
        samples.append(state)
        return ledger.context(state)

    engine = GameEngine(table.connection, "game", snapshot)
    assert engine.context_account(target) is None
    assert not samples and not ledger.accounts


async def _bomb_round(table, rank):
    result = await table.submit(0, rank * 4)
    if not result["game_over"]:
        await table.submit(1, "PASS")
        await table.submit(2, "PASS")


async def test_suspended_witness_is_same_frozen_object(table):
    bridge = Bridge(table)
    table.clock.advance(100)
    await bridge.runner.pause("synthetic")
    account = bridge.runtime.budget
    frozen = account.snapshot()
    table.clock.advance(500000)
    assert table.engine.context_account() is account
    assert table.tools.turn_budget() is account
    assert account.snapshot() == frozen


async def test_input_failure_record_rejects_bare_seat_pause_and_unchanged_old_api(
    table,
):
    before = table.engine.state
    with pytest.raises(GameBoundaryError):
        await table.engine.record_input_failure(
            ToolCall(0, "submit_action", {}, ok=False, ms=0)
        )
    with pytest.raises(GameBoundaryError):
        await table.engine.tool_called(
            ToolCall(Seat.LANDLORD, "submit_action", {}, ok=False, ms=0)
        )
    assert table.engine.state == before
    transition(table, TurnSuspended)
    before = table.engine.state
    with pytest.raises(GameBoundaryError):
        await table.engine.record_input_failure(
            ToolCall(Seat.LANDLORD, "submit_action", {}, ok=False, ms=0)
        )
    assert table.engine.state == before
