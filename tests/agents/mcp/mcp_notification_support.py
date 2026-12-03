"""N1 真运行时/官方客户端测试支撑；诊断只筛选 server/shared 日志。"""

import json
import logging
from contextlib import asynccontextmanager

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from tests.server.http.player_support import PlayerHarness

EXPLICIT = "SyntheticNotificationSecretZeta91"
ACCEPT = {"Accept": "application/json, text/event-stream"}
TRANSPORTS = (
    ("/mcp", "legacy"),
    ("/mcp/", "legacy"),
    ("/mcp", "modern"),
    ("/mcp/", "modern"),
)


def player_at(path):
    instance = PlayerHarness(path)
    instance.table.tools.secrets = (*instance.table.tools.secrets, EXPLICIT)
    return instance


def secret_from(player, source):
    if source == "plain":
        return "unregistered-benign-method"
    return (*player.tokens, player.config.auth.token, EXPLICIT)[source]


def diagnostic_level(caplog, level):
    for name in ("mcp.server", "mcp.shared.jsonrpc_dispatcher"):
        caplog.set_level(level, logger=name)


def server_log(caplog):
    return "\n".join(
        record.getMessage()
        for record in caplog.records
        if record.name.startswith(
            ("mcp.server", "mcp.shared", "pkddz.agents.mcp.mcp_transport")
        )
    )


def free_game(player):
    assert len(player.table.engine.state.events) == 3
    assert player.table.tools.turn_budget().snapshot().queries_left == 16
    assert not player.table.tools.lock.locked()


@asynccontextmanager
async def official(client, path, version):
    url = str(client.base_url).rstrip("/") + path
    async with (
        streamable_http_client(url, http_client=client) as streams,
        ClientSession(*streams) as session,
    ):
        if version == "modern":
            await session.discover()
        else:
            await session.initialize()
        yield session


async def request_template(client, session):
    captured = []

    async def capture(response):
        value = json.loads(response.request.content)
        if value.get("method") == "tools/list":
            captured.append((dict(response.request.headers), value))

    client.event_hooks["response"].append(capture)
    try:
        await session.list_tools()
    finally:
        client.event_hooks["response"].remove(capture)
    headers, value = captured[-1]
    headers.pop("content-length", None)
    return headers, value


def protocol_headers(version):
    headers = dict(ACCEPT)
    if version == "modern":
        headers["Mcp-Protocol-Version"] = "2026-07-28"
    return headers


def logger_state():
    names = (
        "mcp.server.runner",
        "mcp.server._streamable_http_modern",
        "mcp.shared.jsonrpc_dispatcher",
    )
    return [_logger_state(name) for name in names]


def _logger_state(name):
    logger = logging.getLogger(name)
    return logger.level, tuple(logger.filters), tuple(logger.handlers)
