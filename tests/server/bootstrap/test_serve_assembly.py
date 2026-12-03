"""C 真实装配、已有凭证、只读历史与公共预算惰性边界。"""

import sqlite3
from contextlib import asynccontextmanager, nullcontext
from dataclasses import replace

import httpx2
import pytest
from tests.agents.tooling.tool_support import Clock, initial_events
from tests.server.bootstrap.serve_support import PLAYER, REFEREE, fixture_manifest
from tests.server.http.player_support import loopback, mcp_client
from tests.tournament.test_existing_database import lease_process

from pkddz.agents import export_mcp_tools
from pkddz.engine import GameStatus, Seat
from pkddz.server.bootstrap.serve_config import load_manifest
from pkddz.server.serve import ServeDependencies, create_serve_app


@asynccontextmanager
async def running(tmp_path, *, lifespan=True, dependencies=None):
    path, _ = fixture_manifest(tmp_path)
    bundle = create_serve_app(load_manifest(path), REFEREE, dependencies=dependencies)
    await bundle.start()
    try:
        context = nullcontext()
        if lifespan:
            context = bundle.inner.router.lifespan_context(bundle.inner)
        async with context:
            yield bundle
    finally:
        await bundle.close()


async def test_single_connection_hub_schema_and_existing_credentials(tmp_path):
    async with running(tmp_path) as bundle:
        registry = bundle.registry
        access = bundle.mcp.access
        assert access.config.connection is registry.database.connection
        assert access.config.runtime == registry.session
        assert registry.active_budget("game") is None
        before = registry.database.connection.execute(
            "SELECT * FROM credentials"
        ).fetchall()
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(bundle.app), base_url="http://localhost"
        ) as client:
            response = await client.get("/referee/games/game", headers=bearer(REFEREE))
            assert response.status_code == 200
            assert registry.active_budget("game") is None
            assert (
                await client.get("/player/tools", headers=bearer(REFEREE))
            ).status_code == 401
            tools = await client.get("/player/tools", headers=bearer(PLAYER))
            assert tools.status_code == 200
            assert {
                tool["name"]: tool["inputSchema"] for tool in tools.json()["tools"]
            } == {tool["name"]: tool["inputSchema"] for tool in export_mcp_tools()}
            assert registry.active_budget("game").queries_left == 16
        assert (
            before
            == registry.database.connection.execute(
                "SELECT * FROM credentials"
            ).fetchall()
        )
        runtime = registry.game("game")
        assert access.authenticate(f"Bearer {PLAYER}") is registry.session(
            "game", Seat(0)
        )
        assert runtime.database.connection is bundle.database.connection


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


async def test_public_budget_only_attached_open_account_and_no_consumption(tmp_path):
    path, _ = fixture_manifest(tmp_path)
    clock = Clock()
    bundle = create_serve_app(
        load_manifest(path), REFEREE, dependencies=ServeDependencies(clock=clock)
    )
    await bundle.start()
    try:
        registry = bundle.registry
        assert registry.active_budget("unknown") is None
        assert registry.active_budget("game") is None
        runtime = registry.game("game")
        budget = runtime.turn_runtime().budget
        clock.value += 10
        assert registry.active_budget("game") == budget.snapshot()
        assert registry.active_budget("game").queries_left == 16
        assert registry.active_budget("game").submits_left == 2
    finally:
        await bundle.close()


async def test_http_mcp_share_original_budget_and_lock_with_real_protocol(tmp_path):
    async with (
        running(
            tmp_path, lifespan=False, dependencies=ServeDependencies(clock=Clock())
        ) as bundle,
        loopback(bundle) as url,
        httpx2.AsyncClient(
            base_url=url, headers=bearer(PLAYER), trust_env=False
        ) as client,
        mcp_client(client, f"{url}/mcp") as mcp,
    ):
        response = await client.post("/player/tools/get_rules", json={})
        assert response.status_code == 200
        assert not (await mcp.call_tool("get_rules", {})).is_error
        budget = bundle.registry.game("game").tools.turn_budget()
        assert budget.snapshot().queries_left == 14
        assert bundle.registry.active_budget("game") == budget.snapshot()


async def test_start_dealt_is_explicit_and_only_selects_named_games(tmp_path):
    path, document = fixture_manifest(tmp_path, events=initial_events()[:2])
    manifest = load_manifest(path)
    manifest = replace_manifest(manifest, start_dealt_games=("game",))
    bundle = create_serve_app(manifest, REFEREE)
    await bundle.start()
    try:
        assert bundle.registry.active_budget("game") is None
        assert bundle.registry.game("game").engine.state.status == GameStatus.DEALT
        await bundle.start_games()
        assert bundle.registry.game("game").engine.state.status == GameStatus.PLAYING
        assert bundle.registry.active_budget("game").queries_left == 16
        assert document["port"] == 8100
    finally:
        await bundle.close()


def replace_manifest(manifest, **changes):
    return type(manifest).model_validate({**manifest.model_dump(), **changes})


async def test_startup_failure_closes_real_connection_and_releases_lease(tmp_path):
    path, _ = fixture_manifest(tmp_path)
    dependencies = replace(ServeDependencies(), agent_factory=None)
    bundle = create_serve_app(load_manifest(path), REFEREE, dependencies=dependencies)
    with pytest.raises(TypeError):
        await bundle.start()
    with pytest.raises(sqlite3.ProgrammingError):
        bundle.database.connection.execute("SELECT 1")
    assert (await lease_process(tmp_path / "facts.sqlite")).stdout.strip() == "acquired"


async def test_readonly_historical_suspended_does_not_attach_or_block_service(tmp_path):
    path, _ = fixture_manifest(tmp_path)
    bundle = create_serve_app(load_manifest(path), REFEREE)
    await bundle.start()
    await bundle.registry.suspend_manual("game")
    await bundle.close()
    replacement = create_serve_app(load_manifest(path), REFEREE)
    await replacement.start()
    try:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(replacement.app),
            base_url="http://localhost",
            headers=bearer(REFEREE),
        ) as client:
            for suffix in ("", "/events", "/timeline"):
                assert (
                    await client.get(f"/referee/games/game{suffix}")
                ).status_code == 200
            assert replacement.registry.active_budget("game") is None
            assert (await client.post("/referee/games/game/resume")).status_code == 409
            assert replacement.registry.active_budget("game") is None
    finally:
        await replacement.close()


async def test_unattached_terminal_game_is_readable_without_runtime(tmp_path):
    path, _ = fixture_manifest(tmp_path)
    bundle = create_serve_app(load_manifest(path), REFEREE)
    await bundle.start()
    runtime = bundle.registry.game("game")
    await runtime.engine.fault(1, Seat(0), "timeout")
    await bundle.close()
    replacement = create_serve_app(load_manifest(path), REFEREE)
    await replacement.start()
    try:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(replacement.app),
            base_url="http://localhost",
            headers=bearer(REFEREE),
        ) as client:
            assert (await client.get("/referee/games/game/timeline")).status_code == 200
            assert replacement.registry.active_budget("game") is None
            assert (await client.post("/referee/games/game/suspend")).status_code == 409
    finally:
        await replacement.close()
