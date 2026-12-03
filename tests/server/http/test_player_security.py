"""T22 实时认证、终局失效与凭证/异常的持久化负向验证。"""

import asyncio
import json
import traceback
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest
from starlette.testclient import TestClient, WebSocketDenialResponse
from tests.agents.tooling.tool_support import Table, transition
from tests.server.http.player_support import PlayerHarness, clients

from pkddz.agents.mcp.mcp_access import PlayerAccess, PlayerAccessError, token_hash
from pkddz.engine import GameStatus, Seat, TurnResumed, TurnSuspended
from pkddz.store.security import credentials


@pytest.fixture
def player(tmp_path):
    instance = PlayerHarness(tmp_path)
    yield instance
    instance.close()


@pytest.mark.parametrize("path", ["/player/tools", "/mcp", "/mcp/"])
@pytest.mark.parametrize("credential", ["missing", "forged", "referee", "expired"])
async def test_auth_failures_are_uniform_and_do_not_lookup_guessed_identity(
    player, path, credential
):
    async with clients(player) as client:
        headers = player.auth()
        if credential == "missing":
            client.headers.clear()
            headers = {}
        elif credential == "forged":
            headers = {"Authorization": "Bearer synthetic-forged-token"}
        elif credential == "referee":
            headers = {"Authorization": f"Bearer {player.config.auth.token}"}
        elif credential == "expired":
            player.clock.now += timedelta(hours=1)
        before = len(player.lookups)
        response = await client.get(path, headers=headers)
        assert response.status_code == 401
        assert response.json() == {"detail": "Player authentication required"}
        assert len(player.lookups) == before
        assert player.table.tools.turn_budget().snapshot().queries_left == 16


@pytest.mark.parametrize("phase", ["finished", "forfeited"])
async def test_terminal_token_cannot_use_internal_owner_replay(player, phase):
    owner = {"turn_id": 1, "request_id": "terminal-owner", "cards": "?"}
    internal = await player.table.sessions[0].dispatch("submit_action", owner)
    await _finish(player, phase)
    assert player.table.engine.state.status in (
        GameStatus.FINISHED,
        GameStatus.FORFEITED,
    )
    before = player.table.engine.state
    replay = await player.table.sessions[0].dispatch("submit_action", owner)
    assert replay == {**internal, "duplicate": True}
    async with clients(player) as client:
        denied = await client.post("/player/tools/submit_action", json=owner)
        mcp = await client.post(
            "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        )
        assert denied.status_code == mcp.status_code == 401
        assert "reason_code" not in denied.json()
    assert player.table.engine.state == before


async def _finish(player, phase):
    if phase == "forfeited":
        player.table.accounts.fault = "timeout"
        await player.table.engine.submit(Seat.LANDLORD, 1, "fault-end", "3")
        return
    for rank in "34567":
        result = await player.table.submit(0, rank * 4)
        if not result["game_over"]:
            await player.table.submit(1, "PASS")
            await player.table.submit(2, "PASS")


@pytest.mark.parametrize("source", [0, 1, 2, "referee"])
async def test_token_only_hash_in_sql_and_wal_even_when_in_tool_arguments(
    player, caplog, source
):
    token = player.config.auth.token
    if isinstance(source, int):
        token = player.tokens[source]
    trace = []
    player.table.connection.set_trace_callback(trace.append)
    async with clients(player) as client:
        result = await client.post(
            "/player/tools/get_rules", json={"extra": f"prefix{token}suffix"}
        )
        assert result.status_code == 422
        assert token not in result.text
    assert token_hash(player.tokens[0]) in " ".join(trace)
    assert token not in " ".join(trace)
    assert token.encode() not in _storage(player)
    assert token not in caplog.text
    rows = player.table.connection.execute(
        "SELECT token_hash FROM credentials"
    ).fetchall()
    assert {row[0] for row in rows} == {token_hash(value) for value in player.tokens}


def _storage(player):
    wal = Path(f"{player.path}-wal")
    content = player.path.read_bytes()
    if wal.exists():
        content += wal.read_bytes()
    return content


async def test_unknown_internal_exception_is_fixed_safe_and_cancellation_propagates(
    player, monkeypatch, caplog
):
    async def broken(*_args):
        raise OSError(f"synthetic internal failure {player.tokens[0]}")

    monkeypatch.setattr(player.table.engine, "submit", broken)
    async with clients(player) as client:
        result = await client.post(
            "/player/tools/submit_action",
            json={"turn_id": 1, "request_id": "broken", "cards": "3"},
        )
        assert result.status_code == 503
        assert result.json() == {"detail": "Resource unavailable"}
    assert player.tokens[0] not in caplog.text
    assert player.tokens[0].encode() not in _storage(player)
    assert not player.table.tools.lock.locked()
    with pytest.raises(PlayerAccessError) as error:
        await player.access.call(player.auth()["Authorization"], "submit_action", {})
    assert player.tokens[0] not in "".join(traceback.format_exception(error.value))
    assert error.value.__context__ is error.value.__cause__ is None

    async def cancelled(*_args):
        raise asyncio.CancelledError

    monkeypatch.setattr(player.table.tools, "dispatch", cancelled)
    with pytest.raises(asyncio.CancelledError):
        await player.access.call(player.auth()["Authorization"], "get_rules", {})
    assert not player.table.tools.lock.locked()


async def test_credential_revocation_is_checked_after_waiting_for_runtime_lock(player):
    reached = asyncio.Event()

    def runtime(game_id, seat):
        reached.set()
        return player.runtime(game_id, seat)

    access = PlayerAccess(replace(player.access.config, runtime=runtime))
    async with player.table.tools.acquire_lock():
        pending = asyncio.create_task(
            access.call(player.auth()["Authorization"], "get_rules", {})
        )
        await reached.wait()
        credentials.delete_credential(
            player.table.connection, token_hash(player.tokens[0])
        )
    with pytest.raises(PlayerAccessError) as error:
        await pending
    assert error.value.status == 401
    assert player.table.tools.turn_budget().snapshot().queries_left == 16


async def test_same_game_fresh_runtime_provider_fails_closed(player, tmp_path):
    other = Table(tmp_path / "other-runtime.sqlite")
    try:
        choices = [player.table]

        def runtime(game_id, seat):
            assert game_id == "game"
            return choices[0].sessions[seat]

        access = PlayerAccess(replace(player.access.config, runtime=runtime))
        access.authenticate(player.auth()["Authorization"])
        choices[0] = other
        with pytest.raises(PlayerAccessError) as error:
            await access.call(player.auth()["Authorization"], "get_rules", {})
        assert error.value.status == 503
        assert other.tools.turn_budget().snapshot().queries_left == 16
    finally:
        other.close()


async def test_suspended_runtime_preserves_owner_replay_then_resumes_same_account(
    player,
):
    args = {"turn_id": 1, "request_id": "suspended-owner", "cards": "?"}
    first = await player.table.sessions[0].dispatch("submit_action", args)
    account = player.table.tools.turn_budget()
    transition(player.table, TurnSuspended)
    account.suspend()
    async with clients(player) as client:
        replay = await client.post("/player/tools/submit_action", json=args)
        assert replay.json() == {**first, "duplicate": True}
        blocked = await client.post("/player/tools/get_rules", json={})
        assert blocked.status_code == 409
        transition(player.table, TurnResumed)
        account.resume()
        resumed = await client.post("/player/tools/get_rules", json={})
        assert resumed.status_code == 200
    assert player.table.tools.turn_budget() is account


@pytest.mark.parametrize("seat", [0, 1, 2])
async def test_player_cannot_access_referee_and_body_cannot_select_seat(player, seat):
    async with clients(player) as client:
        response = await client.get("/referee/games/game", headers=player.auth(seat))
        assert response.status_code == 401
        own = await client.post(
            "/player/tools/get_observation", json={}, headers=player.auth(seat)
        )
        assert own.json()["my_seat"] == seat
        visible = json.dumps(own.json())
        assert "hands" not in own.json()
        assert "seed" not in visible and "card_ids" not in visible
        guessed = await client.post(
            "/player/tools/get_observation",
            json={"seat": (seat + 1) % 3, "game_id": "other"},
            headers=player.auth(seat),
        )
        assert guessed.status_code == 422


def test_issued_player_cannot_become_ws_director(player):
    with (
        TestClient(player.app) as client,
        pytest.raises(WebSocketDenialResponse) as error,
        client.websocket_connect("/ws/sync?role=director", headers=player.auth()),
    ):
        pytest.fail("player credential escalated")
    assert error.value.status_code == 401
