"""真实 pkddz serve 单 PID SIGTERM 与应用显式关闭/跨进程 lease 实证。"""

import asyncio
import json
import socket
import sys
from pathlib import Path

import httpx2
import pytest
from tests.server.bootstrap.serve_process_support import CliProcess
from tests.server.bootstrap.serve_support import PLAYER, REFEREE, fixture_manifest


@pytest.mark.parametrize("source", ["file", "env"])
async def test_actual_cli_pid_sigterm_explicitly_closes_database_before_exit(
    tmp_path, source
):
    service = CliProcess(tmp_path)
    await service.start(source=source)
    try:
        async with httpx2.AsyncClient(base_url=service.url, trust_env=False) as client:
            assert (await client.get("/director")).status_code == 200
            response = await client.get("/referee/games/game", headers=bearer(REFEREE))
            assert response.status_code == 200 and response.json()["budget"] is None
            assert (
                await client.get("/player/tools", headers=bearer(REFEREE))
            ).status_code == 401
            assert (
                await client.get("/player/tools", headers=bearer(PLAYER))
            ).status_code == 200
    finally:
        service.terminate()
        await service.finish()
    closed = await service.wait_event("registry_closed_alive", lease="acquired")
    assert closed["pid"] == service.process.pid
    assert (await service.wait_event("registry_open"))["lease"] == "blocked"
    assert not any(
        REFEREE in line or PLAYER in line for line in service.stdout + service.stderr
    )


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


async def held_body(service, path, body, *, method="POST", credential=PLAYER):
    reader, writer = await asyncio.open_connection("127.0.0.1", service.port)
    headers = (
        f"{method} {path} HTTP/1.1\r\nHost: 127.0.0.1:{service.port}\r\n"
        f"Authorization: Bearer {credential}\r\nContent-Length: {len(body)}\r\n"
        "Content-Type: application/json\r\n"
        "Accept: application/json, text/event-stream\r\n"
        "Connection: close\r\n\r\n"
    )
    writer.write(headers.encode() + body[:1])
    await writer.drain()
    return reader, writer


@pytest.mark.parametrize("timeout", [0.05, 5.0])
async def test_sigterm_gate_precedes_framework_wait_for_http_and_mcp(tmp_path, timeout):
    service = CliProcess(tmp_path)
    await service.start(timeout=timeout)
    body = b"{}"
    initialize = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2026-07-28",
                "capabilities": {},
                "clientInfo": {"name": "C-synthetic", "version": "1"},
            },
        }
    ).encode()
    http_reader, http_writer = await held_body(service, "/player/tools/get_rules", body)
    mcp_reader, mcp_writer = await held_body(service, "/mcp", initialize)
    try:
        await service.wait_event("request_wait", count=2)
        service.terminate()
        await service.wait_event("gate_closed", count=2)
        async with httpx2.AsyncClient(base_url=service.url, trust_env=False) as client:
            assert (await client.get("/director")).status_code == 503
        if timeout < 1:
            failure = await service.wait_event("drained", drained=False)
            assert failure["sql_open"] == 1 and failure["lease"] == "blocked"
        http_writer.write(body[1:])
        mcp_writer.write(initialize[1:])
        await http_writer.drain()
        await mcp_writer.drain()
        assert b"200 OK" in await asyncio.wait_for(http_reader.read(), 5)
        assert b"200 OK" in await asyncio.wait_for(mcp_reader.read(), 5)
    finally:
        http_writer.close()
        mcp_writer.close()
        await service.finish()
    await service.wait_event("registry_closed_alive", lease="acquired")
    assert_exit_order(service)


def assert_exit_order(service):
    events = [row["event"] for row in service.events]
    assert events.index("gate_closed") < events.index("mcp_exited")
    assert events.index("mcp_exited") < events.index("database_closed")
    assert service.process.returncode != 0


async def test_occupied_port_startup_failure_explicitly_releases_lease(tmp_path):
    path, _ = fixture_manifest(tmp_path)
    service = CliProcess(tmp_path)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        process = await asyncio.create_subprocess_exec(
            str(Path(sys.executable).parent / "pkddz"),
            "serve",
            str(path),
            "--referee-token-env",
            "C_SYNTHETIC_REFEREE",
            "--port",
            str(listener.getsockname()[1]),
            env=service._environment(),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        output, errors = await asyncio.wait_for(process.communicate(), 10)
    (tmp_path / "occupied-stdout.log").write_bytes(output)
    (tmp_path / "occupied-stderr.log").write_bytes(errors)
    assert process.returncode != 0
    facts = [
        json.loads(line.removeprefix("C_TRACE "))
        for line in output.decode().splitlines()
    ]
    assert any(
        row["event"] == "registry_closed_alive" and row["lease"] == "acquired"
        for row in facts
    )
