"""B1 生命周期真实 SQLite 前缀、拒绝、幂等与安全 detail。"""

from contextlib import closing

import pytest
from event_fixtures import initial_events, landlord_win_events
from game_fixtures import context, database

from pkddz.engine import GameBoundaryError, GameEngine, GameStatus, Seat
from pkddz.store import read_events


async def suspend(engine, turn_id=1):
    return await engine.suspend(turn_id, "manual", "hold")


async def resume(engine, turn_id=1):
    return await engine.resume(turn_id)


async def fault(engine, turn_id=1):
    return await engine.fault(turn_id, Seat.LANDLORD, "timeout")


@pytest.mark.parametrize("operation", [suspend, resume, fault])
@pytest.mark.parametrize("turn_id", [True, False, 0, -1, 1.0, "1", None, 2])
async def test_invalid_turn_is_boundary_and_zero_write(tmp_path, operation, turn_id):
    with closing(database(tmp_path / "game.db")) as connection:
        engine = GameEngine(connection, "game", context)
        before = engine.state
        with pytest.raises(GameBoundaryError):
            await operation(engine, turn_id)
        assert engine.state is before
        assert len(read_events(connection, "game")) == len(before.events)


@pytest.mark.parametrize("operation", [suspend, resume, fault])
@pytest.mark.parametrize(
    "events", [initial_events()[:1], initial_events()[:2], landlord_win_events()]
)
async def test_inactive_states_reject_lifecycle(tmp_path, operation, events):
    with closing(database(tmp_path / "game.db", events)) as connection:
        engine = GameEngine(connection, "game", context)
        before = engine.state
        with pytest.raises(GameBoundaryError):
            await operation(engine)
        assert engine.state is before


@pytest.mark.parametrize("operation", [suspend, resume, fault])
async def test_drift_is_checked_before_idempotence_without_adopting(
    tmp_path, operation
):
    with closing(database(tmp_path / "game.db")) as connection:
        engine = GameEngine(connection, "game", context)
        other = GameEngine(connection, "game", context)
        await other.suspend(1, "manual", "other")
        before = engine.state
        with pytest.raises(GameBoundaryError, match="前缀"):
            await operation(engine)
        assert engine.state is before
        assert len(read_events(connection, "game")) == 4


async def test_lifecycle_idempotence_notification_and_redaction(tmp_path):
    observed = []

    async def notification(state, events):
        assert read_events(connection, "game")[-1]["seq"] >= events[-1].seq
        observed.append((state, events))

    with closing(database(tmp_path / "game.db")) as connection:
        engine = GameEngine(connection, "game", context, after_commit=notification)
        before = engine.state
        assert await engine.resume(1) is before
        state = await engine.suspend(
            1, "provider_error", "sk-private-secret " + "x" * 400
        )
        assert state.status == GameStatus.SUSPENDED
        detail = state.events[-1].payload.detail
        assert "sk-private-secret" not in detail
        assert "[REDACTED]" in detail
        assert len(detail) <= 200
        assert await suspend(engine) is state
        with pytest.raises(GameBoundaryError):
            await engine.fault(1, Seat.LANDLORD, "timeout")
        resumed = await engine.resume(1)
        assert await engine.resume(1) is resumed
        await engine.fault(1, Seat.LANDLORD, "no_submit")
        with pytest.raises(GameBoundaryError):
            await suspend(engine)
        await engine.drain_notifications()
        assert [events[0].type for _, events in observed] == [
            "TurnSuspended",
            "TurnResumed",
            "GameForfeited",
        ]


@pytest.mark.parametrize("seat", [0, True, "0", Seat.FARMER_ONE, Seat.FARMER_TWO])
async def test_fault_requires_trusted_current_seat(tmp_path, seat):
    with closing(database(tmp_path / "game.db")) as connection:
        engine = GameEngine(connection, "game", context)
        with pytest.raises(GameBoundaryError):
            await engine.fault(1, seat, "timeout")
        assert len(engine.state.events) == 3


@pytest.mark.parametrize("cause", ["secret-sk-private", None, "illegal_twice", 1])
async def test_invalid_causes_are_safe_boundary_errors(tmp_path, cause):
    with closing(database(tmp_path / "game.db")) as connection:
        engine = GameEngine(connection, "game", context)
        with pytest.raises(GameBoundaryError) as caught:
            await engine.suspend(1, cause, "sk-private")
        assert "sk-private" not in str(caught.value)
        with pytest.raises(GameBoundaryError):
            await engine.fault(1, Seat.LANDLORD, cause)


async def test_equal_length_foreign_prefix_is_not_accepted(tmp_path):
    with closing(database(tmp_path / "game.db")) as connection:
        engine = GameEngine(connection, "game", context)
        before = engine.state
        # 真实本机 SQL 模拟非协作写者；普通 pkddz 不绕过 append-only trigger。
        connection.execute("DROP TRIGGER events_no_update")
        connection.execute(
            "UPDATE events SET payload_json = json_set(payload_json, "
            "'$.deadline_ms', 120001) WHERE seq = 2"
        )
        connection.commit()
        with pytest.raises(GameBoundaryError, match="前缀"):
            await engine.resume(1)
        assert engine.state is before
        assert len(read_events(connection, "game")) == 3
