"""Q022 恢复、换回合、关闭/过期引擎和旧桥的真实账户见证回归。"""

from contextlib import suppress
from dataclasses import replace

import pytest
from tests.agents.tooling.tool_repair_support import Bridge, MutableLifecycle
from tests.agents.tooling.tool_repair_support import (
    control_operation as _control_operation,
)
from tests.agents.tooling.tool_support import Accounts, Table

from pkddz.agents.runtime.agent_types import (
    ProviderFailure,
    RetryableProviderError,
    UncertainExecutionError,
)
from pkddz.agents.tooling.tool_boundary import PlayerToolBoundary
from pkddz.agents.tooling.tools import PlayerTools, ToolInputError
from pkddz.engine import Budget, GameBoundaryError, GameEngine, Seat
from pkddz.store import open_database


@pytest.fixture
def table(tmp_path):
    instance = Table(tmp_path / "ownership.db")
    yield instance
    instance.close()


async def test_recovered_fresh_account_matches_witness_and_retains_real_counts(table):
    bridge = Bridge(table)
    await bridge.execute("get_rules", {})
    await table.sessions[0].dispatch("get_rules", {})
    old_account = bridge.runtime.budget
    path = table.connection.execute("PRAGMA database_list").fetchone()[2]
    table.connection.close()
    table.connection = open_database(path)
    table.accounts = Accounts(
        table.clock, Budget(time_left_ms=120000, queries_left=14, submits_left=2)
    )
    table.engine = GameEngine(table.connection, "game", table.accounts.context)
    table.tools = PlayerTools(table.connection, table.engine, table.accounts.budget_for)
    table.sessions = tuple(table.tools.session(seat) for seat in Seat)
    recovered = table.tools.turn_budget()
    assert recovered is table.engine.context_account()
    assert recovered is not old_account and recovered.snapshot().queries_left == 14
    before = table.engine.state
    for name in ("prepare", "dispatch", "fault", "suspend", "resume"):
        with suppress(GameBoundaryError):
            await _control_operation(bridge.boundary, name)
    assert table.engine.state == before
    table.accounts.initial = None
    await table.sessions[0].dispatch("get_rules", {})
    assert recovered.snapshot().queries_left == 13
    await table.submit(0, "3", "recovered-action")
    current = table.tools.turn_budget()
    assert current is table.engine.context_account()
    assert current is not recovered and current.snapshot().queries_left == 16


async def test_restart_cannot_supply_default_full_budget_over_existing_calls(table):
    await table.sessions[0].dispatch("get_rules", {})
    await table.sessions[0].dispatch("get_rules", {})
    fresh = Accounts(table.clock)
    engine = GameEngine(table.connection, "game", fresh.context)
    before = table.engine.state
    with pytest.raises(GameBoundaryError, match="恢复账户余额"):
        PlayerTools(table.connection, engine, fresh.budget_for)
    assert table.engine.state == before
    assert table.tools.turn_budget().snapshot().queries_left == 14


async def test_stale_engine_prefix_cannot_activate_old_bridge(table):
    bridge = Bridge(table)
    other = GameEngine(table.connection, "game", table.accounts.context)
    await other.submit(Seat.LANDLORD, 1, "external-advance", "3")
    before = other.state
    for name in ("prepare", "dispatch", "fault", "suspend", "resume"):
        with pytest.raises(GameBoundaryError, match="事件前缀已过期"):
            await _control_operation(bridge.boundary, name)
    assert other.state == before


async def test_t20_rollback_releases_lease_before_suspended_backoff(table):
    bridge = Bridge(table)
    attempts = []

    def flaky(text):
        attempts.append(text)
        table.clock.advance(80)
        if len(attempts) == 1:
            raise RetryableProviderError(
                ProviderFailure.NETWORK, "synthetic provider fault"
            )
        return text

    async def wait(_milliseconds):
        assert not table.tools.lock.locked()
        frozen = bridge.runtime.budget.snapshot()
        table.clock.advance(5000)
        assert bridge.runtime.budget.snapshot() == frozen

    table.tools._filter = flaky
    bridge.runner.wait = wait
    result = await bridge.execute(
        "submit_action", {"cards": "3", "request_id": "retry", "taunt": "safe"}
    )
    assert result.accepted
    assert len(attempts) == 2
    assert bridge.runtime.budget.snapshot().submits_left == 1
    assert bridge.runtime.budget.snapshot().time_left_ms == 119920


async def test_user_filter_cannot_turn_unknown_failure_into_known_schema_failure(table):
    bridge = Bridge(table)

    def unknown(_text):
        raise ToolInputError("synthetic unconfirmed custom filter failure")

    table.tools._filter = unknown
    args = {"cards": "3", "request_id": "unknown-filter", "taunt": "safe"}
    with pytest.raises(ToolInputError):
        await bridge.execute("submit_action", args)
    account = bridge.runtime.budget
    assert next(iter(account._calls.values())).outcome.value == "unknown"
    with pytest.raises(UncertainExecutionError):
        await bridge.execute("submit_action", args)
    assert account.snapshot().submits_left == 1


async def test_lifecycle_boolean_turn_id_is_not_integer_identity(table):
    lifecycle = MutableLifecycle(table, Seat.LANDLORD)
    boundary = PlayerToolBoundary(
        table.sessions[0], table.tools.turn_budget(), lifecycle
    )
    lifecycle.current_binding = replace(lifecycle.binding, turn_id=True)
    before = table.engine.state
    with pytest.raises(GameBoundaryError):
        await boundary.resume()
    assert table.engine.state == before


async def test_known_schema_terminal_recovers_without_business_cache_or_new_attempt(
    table,
):
    with pytest.raises(ToolInputError):
        await table.sessions[0].dispatch(
            "submit_action",
            {
                "turn_id": 1,
                "request_id": "known",
                "cards": "3",
                "emotion": "invalid",
            },
        )
    path = table.connection.execute("PRAGMA database_list").fetchone()[2]
    table.connection.close()
    table.connection = open_database(path)
    table.accounts = Accounts(
        table.clock, Budget(time_left_ms=120000, queries_left=16, submits_left=1)
    )
    table.engine = GameEngine(table.connection, "game", table.accounts.context)
    table.tools = PlayerTools(table.connection, table.engine, table.accounts.budget_for)
    table.sessions = tuple(table.tools.session(seat) for seat in Seat)
    bridge = Bridge(table)
    before = table.engine.state
    result = await bridge.execute(
        "submit_action", {"cards": "3", "request_id": "known"}
    )
    assert result.response["error"] == "INVALID_TOOL_ARGUMENTS"
    assert table.engine.state == before and not bridge.runtime.budget._calls
    assert bridge.runtime.budget.snapshot().submits_left == 1
    table.accounts.initial = None
    assert (
        await bridge.execute("submit_action", {"cards": "3", "request_id": "corrected"})
    ).accepted
    assert bridge.runtime.budget.snapshot().submits_left == 0
