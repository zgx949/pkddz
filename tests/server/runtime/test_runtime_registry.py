"""B1 实际引擎/工具/账户身份、单主租约、fail-closed 和手动暂停。"""

import asyncio
import sqlite3

import pytest
from tests.agents.tooling.tool_support import initial_events
from tests.server.runtime.runtime_support import RuntimeHarness, seed, utc
from tests.tournament.test_existing_database import lease_process

from pkddz.agents import PlayerTools
from pkddz.engine import GameBoundaryError, GameStatus, Seat
from pkddz.server import AppExtensions, RuntimeRegistry, create_app
from pkddz.store import LlmCall, append_llm_call
from pkddz.tournament import ConfigError, open_track_database


@pytest.fixture
async def runtime(tmp_path):
    instance = RuntimeHarness(tmp_path, extra_game=True)
    yield instance
    await instance.close()


async def test_seven_identity_witnesses_unique_game_and_double_owner(runtime):
    registry = runtime.registry
    game = registry.game("game")
    assert registry.game("game") is game
    binding = game.lifecycle().binding
    state = game.engine.state
    assert binding.game_id is game.engine.game_id
    assert binding.turn_id is state.turn.payload.turn_id
    assert binding.seat is state.next_seat
    assert binding.engine is game.engine is game.tools.engine
    assert binding.connection is registry.database.connection is game.tools.connection
    assert binding.lock is game.tools.lock
    assert binding.budget is game.turn_runtime().budget is game.tools.turn_budget()
    assert game.engine.context_account() is binding.budget
    assert game.boundary().budget is binding.budget
    assert registry.session("game", Seat.LANDLORD) is game.sessions[Seat.LANDLORD]
    game.engine.claim_runtime(game.tools)
    with pytest.raises(GameBoundaryError, match="另一"):
        PlayerTools(binding.connection, game.engine, game.budget_for)
    assert (await lease_process(runtime.path)).stdout.strip() == "blocked"
    with pytest.raises(ConfigError):
        RuntimeRegistry.open(runtime.path, runtime.clock, utc)


async def test_hub_is_the_actual_app_hub_and_rebinding_is_rejected(runtime):
    runtime.registry.bind_hub(runtime.app.state.sync_hub)
    with pytest.raises(GameBoundaryError, match="另一 SyncHub"):
        create_app(runtime.config, AppExtensions(on_hub=runtime.registry.bind_hub))


async def test_two_games_are_isolated_and_same_task_lock_is_reentrant(runtime):
    first = runtime.registry.game("game")
    second = runtime.registry.game("other")
    assert first.engine is not second.engine
    assert first.tools.lock is not second.tools.lock
    assert first.turn_runtime().budget is not second.turn_runtime().budget
    async with first.tools.acquire_lock():
        async with first.tools.acquire_lock():
            result = await first.sessions[Seat.LANDLORD].dispatch("get_rules", {})
        other = await second.sessions[Seat.LANDLORD].dispatch("get_rules", {})
    assert result == other
    assert first.tools.turn_budget().snapshot().queries_left == 15
    assert second.tools.turn_budget().snapshot().queries_left == 15
    await asyncio.gather(
        first.sessions[Seat.LANDLORD].dispatch("get_rules", {}),
        second.sessions[Seat.LANDLORD].dispatch("get_rules", {}),
    )
    assert first.tools.turn_budget().snapshot().queries_left == 14
    assert second.tools.turn_budget().snapshot().queries_left == 14
    await runtime.registry.suspend_manual("game")
    assert second.engine.state.status == GameStatus.PLAYING


async def test_manual_control_freezes_exact_budget_and_is_idempotent(runtime):
    game = runtime.registry.game("game")
    account = game.tools.turn_budget()
    runtime.clock.advance(100)
    before = account.snapshot()
    suspended = await runtime.registry.suspend_manual("game")
    seq = game.manual_suspension_seq
    runtime.clock.advance(9000)
    assert account.snapshot() == before
    assert await runtime.registry.suspend_manual("game") is suspended
    assert game.manual_suspension_seq == seq
    resumed = await runtime.registry.resume_manual("game")
    assert resumed.status == GameStatus.PLAYING
    assert game.manual_suspension_seq is None
    assert account.snapshot() == before
    assert await runtime.registry.resume_manual("game") is resumed
    runtime.clock.advance(123)
    assert account.snapshot().time_left_ms == before.time_left_ms - 123
    assert game.tools.turn_budget() is account
    await game.engine.fault(1, Seat.LANDLORD, "timeout")
    with pytest.raises(GameBoundaryError):
        await runtime.registry.suspend_manual("game")
    with pytest.raises(GameBoundaryError):
        await runtime.registry.resume_manual("game")


async def test_lifecycle_only_delegates_budget_and_other_owner_cannot_resume(runtime):
    game = runtime.registry.game("game")
    lifecycle = game.lifecycle()
    before = lifecycle.binding.budget.snapshot()
    await lifecycle.suspend("platform", cause="provider_error")
    runtime.clock.advance(10)
    assert lifecycle.binding.budget.snapshot().time_left_ms == before.time_left_ms - 10
    with pytest.raises(GameBoundaryError, match="不属于"):
        await runtime.registry.resume_manual("game")
    with pytest.raises(GameBoundaryError, match="不属于"):
        await runtime.registry.suspend_manual("game")
    await lifecycle.resume()
    await game.engine.drain_notifications()


async def test_dealt_starts_and_opens_only_one_account(tmp_path):
    instance = RuntimeHarness(tmp_path, events=initial_events()[:2])
    try:
        game = instance.registry.game("game")
        assert game.engine.context_account() is None
        await game.start()
        account = game.turn_runtime().budget
        await game.start()
        assert game.tools.turn_budget() is account
        assert game.engine.state.turn.payload.turn_id == 1
    finally:
        await instance.close()


async def test_unowned_prestartup_suspension_fails_closed(tmp_path):
    instance = RuntimeHarness(tmp_path)
    await instance.registry.suspend_manual("game")
    await instance.close()
    reopened = RuntimeRegistry.open(instance.path, instance.clock, utc)
    reopened.bind_hub(instance.app.state.sync_hub)
    try:
        with pytest.raises(GameBoundaryError, match="启动前暂停"):
            reopened.game("game")
    finally:
        await reopened.close()


async def test_restart_midturn_tool_audit_rejected(runtime):
    game = runtime.registry.game("game")
    await game.sessions[Seat.LANDLORD].dispatch("get_rules", {})
    await runtime.close()
    reopened = RuntimeRegistry.open(runtime.path, runtime.clock, utc)
    reopened.bind_hub(runtime.app.state.sync_hub)
    try:
        with pytest.raises(GameBoundaryError, match="中段"):
            reopened.game("game")
    finally:
        await reopened.close()


@pytest.mark.parametrize("response,error", [(None, "UNKNOWN"), ({"ok": True}, None)])
async def test_restart_with_current_turn_llm_audit_rejected(tmp_path, response, error):
    path = tmp_path / "audit.db"
    with open_track_database(path) as database:
        seed(database)
        append_llm_call(
            database.connection,
            LlmCall(
                game_id="game",
                turn_id=1,
                seat=0,
                agent_id="agent0",
                request={},
                response=response,
                input_tokens=0,
                output_tokens=0,
                cost_usd=0,
                latency_ms=0,
                error=error,
                ts=utc(),
            ),
        )
    registry = RuntimeRegistry.open(path, lambda: 0, utc)
    # 真实 app 装配产生 hub，禁止新造 hub 或全局查找。
    other = RuntimeHarness(tmp_path / "app")
    registry.bind_hub(other.app.state.sync_hub)
    try:
        with pytest.raises(GameBoundaryError, match="审计"):
            registry.game("game")
    finally:
        await registry.close()
        await other.close()


async def test_incomplete_old_audit_maps_to_boundary_conflict(runtime):
    connection = runtime.registry.database.connection
    connection.execute(
        "INSERT INTO llm_calls (game_id, turn_id, seat, agent_id, request_json, "
        "input_tokens, output_tokens, cost_usd, latency_ms) "
        "VALUES ('other', 1, 0, 'agent0', '{}', 0, 0, 0, 0)"
    )
    connection.commit()
    with pytest.raises(GameBoundaryError, match="不完整审计"):
        runtime.registry.game("other")


async def test_manual_sql_failure_preserves_budget_and_owner(runtime):
    game = runtime.registry.game("game")
    account = game.tools.turn_budget()
    connection = runtime.registry.database.connection
    connection.execute(
        "CREATE TRIGGER fail_cache BEFORE UPDATE ON games "
        "BEGIN SELECT RAISE(ABORT, 'rollback'); END"
    )
    with pytest.raises(sqlite3.IntegrityError):
        await runtime.registry.suspend_manual("game")
    assert game.manual_suspension_seq is None
    runtime.clock.advance(10)
    assert account.snapshot().time_left_ms == 119990
    connection.execute("DROP TRIGGER fail_cache")
    await runtime.registry.suspend_manual("game")
    owner = game.manual_suspension_seq
    connection.execute(
        "CREATE TRIGGER fail_cache BEFORE UPDATE ON games "
        "BEGIN SELECT RAISE(ABORT, 'rollback'); END"
    )
    with pytest.raises(sqlite3.IntegrityError):
        await runtime.registry.resume_manual("game")
    runtime.clock.advance(100)
    assert account.snapshot().time_left_ms == 119990
    assert game.manual_suspension_seq == owner
    assert game.engine.state.status == GameStatus.SUSPENDED
    connection.execute("DROP TRIGGER fail_cache")
    await runtime.registry.resume_manual("game")


async def test_terminal_runtime_is_readonly_after_reopen(runtime):
    game = runtime.registry.game("game")
    await game.engine.fault(1, Seat.LANDLORD, "no_submit")
    await runtime.close()
    reopened = RuntimeRegistry.open(runtime.path, runtime.clock, utc)
    reopened.bind_hub(runtime.app.state.sync_hub)
    try:
        terminal = reopened.game("game")
        assert terminal.engine.state.status == GameStatus.FORFEITED
        with pytest.raises(GameBoundaryError):
            await terminal.start()
        with pytest.raises(GameBoundaryError):
            await reopened.suspend_manual("game")
        with pytest.raises(GameBoundaryError):
            await reopened.resume_manual("game")
    finally:
        await reopened.close()


async def test_new_turn_changes_account_and_old_boundary_cannot_control(runtime):
    game = runtime.registry.game("game")
    old = game.turn_runtime()
    boundary = game.boundary()
    await game.sessions[Seat.LANDLORD].dispatch(
        "submit_action",
        {
            "turn_id": 1,
            "request_id": "play",
            "cards": "3",
        },
    )
    current = game.turn_runtime()
    assert current is not old
    assert current.turn_id == 2
    assert current.budget.snapshot().queries_left == 16
    await boundary.suspend("old", cause="manual")
    assert game.engine.state.status == GameStatus.PLAYING
    assert game.tools.turn_budget() is current.budget


async def test_other_task_cannot_inherit_reentrant_lock(runtime):
    game = runtime.registry.game("game")
    attempted = asyncio.Event()
    acquired = asyncio.Event()

    async def other():
        attempted.set()
        async with game.tools.acquire_lock():
            acquired.set()

    async with game.tools.acquire_lock():
        task = asyncio.create_task(other())
        await attempted.wait()
        assert not acquired.is_set()
    await asyncio.wait_for(task, 1)
    assert acquired.is_set()
