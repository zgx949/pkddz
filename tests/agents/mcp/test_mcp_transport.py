"""F1/F2：真实 SDK 畸形封套/拒绝与局部 JSON/SSE 分片错误边界。"""

import asyncio
import json
import logging
from contextlib import asynccontextmanager

import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server.transport_security import TransportSecuritySettings
from tests.server.http.player_support import PlayerHarness, clients

from pkddz.agents.mcp.mcp_transport import SafeMcpSend
from pkddz.agents.mcp_server import McpServer
from pkddz.server import AppExtensions, create_app
from pkddz.server.http.player_api import create_player_router

_EXPLICIT = "SyntheticTransportSecretZeta91"
_ACCEPT = {"Accept": "application/json, text/event-stream"}


@pytest.fixture
def player(tmp_path):
    instance = PlayerHarness(tmp_path)
    instance.table.tools.secrets = (*instance.table.tools.secrets, _EXPLICIT)
    yield instance
    instance.close()


@asynccontextmanager
async def _official(client, path, version):
    async with (
        streamable_http_client(
            f"http://127.0.0.1{path}", http_client=client
        ) as streams,
        ClientSession(*streams) as session,
    ):
        if version == "modern":
            await session.discover()
        else:
            await session.initialize()
        yield session


def _secret(player, source):
    return (*player.tokens, player.config.auth.token, _EXPLICIT)[source]


def _malformed(shape, secret):
    if shape == "scalar":
        return secret
    if shape == "jsonrpc":
        return {"jsonrpc": secret, "id": 9, "method": "tools/list"}
    return {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": secret}


@pytest.mark.parametrize(
    "transport",
    [("/mcp", "legacy"), ("/mcp/", "legacy"), ("/mcp", "modern"), ("/mcp/", "modern")],
)
@pytest.mark.parametrize("source", range(5))
@pytest.mark.parametrize("shape", ["scalar", "jsonrpc", "params"])
async def test_sdk_malformed_secret_envelope_is_safe_and_free(
    player, transport, source, shape, caplog
):
    path, version = transport
    secret = _secret(player, source)
    async with clients(player) as client, _official(client, path, version) as session:
        assert len((await session.list_tools()).tools) == 5
        headers = dict(_ACCEPT)
        if version == "modern":
            headers["Mcp-Protocol-Version"] = "2026-07-28"
        response = await client.post(
            path, headers=headers, json=_malformed(shape, secret)
        )
        assert response.status_code == 400
        assert secret not in response.text and secret not in caplog.text
        assert response.json()["error"]["code"] in (-32600, -32602)
        assert int(response.headers["content-length"]) == len(response.content)
        assert len(player.table.engine.state.events) == 3
        assert player.table.tools.turn_budget().snapshot().queries_left == 16


@pytest.mark.parametrize("path", ["/mcp", "/mcp/"])
@pytest.mark.parametrize("rejection", [("Host", 421), ("Origin", 403)])
@pytest.mark.parametrize("source", range(5))
async def test_secret_header_rejection_logs_only_static_diagnostic(
    player, path, rejection, source, caplog
):
    header, status = rejection
    secret = _secret(player, source)
    async with clients(player) as client:
        response = await client.post(
            path,
            json={"jsonrpc": "2.0", "id": 9, "method": "tools/list"},
            headers={**_ACCEPT, header: secret},
        )
        assert response.status_code == status
        assert secret not in caplog.text and secret not in response.text
        assert f"Rejected MCP {header} header" in caplog.text
        assert not any(
            record.name == "mcp.server.transport_security" for record in caplog.records
        )
        assert len(player.table.engine.state.events) == 3


@pytest.mark.parametrize("path", ["/mcp", "/mcp/"])
async def test_transport_exception_graph_is_safe_and_cancellation_propagates(
    player, path, monkeypatch, caplog
):
    def fail():
        try:
            raise ValueError(_EXPLICIT)
        except ValueError:
            raise ExceptionGroup(
                player.tokens[0], [RuntimeError(player.tokens[1])]
            ) from None

    async def broken(*_args):
        fail()

    monkeypatch.setattr(player.mcp.manager, "handle_request", broken)
    async with clients(player) as client:
        result = await client.post(path, json={})
        assert result.status_code == 503
        assert result.json() == {"detail": "Resource unavailable"}
        assert all(secret not in caplog.text for secret in (*player.tokens, _EXPLICIT))
        assert "MCP transport failed" in caplog.text

        async def cancelled(*_args):
            raise asyncio.CancelledError

        monkeypatch.setattr(player.mcp.manager, "handle_request", cancelled)
        with pytest.raises(asyncio.CancelledError):
            await client.post(path, json={})
    assert len(player.table.engine.state.events) == 3


def _error_payload(code=-32602):
    return json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 19,
            "_meta": {"safe": True},
            "error": {"code": code, "message": _EXPLICIT, "data": {"cause": _EXPLICIT}},
        },
        indent=2,
    ).encode()


async def _send_chunks(adapter, body, chunk_size):
    for offset in range(0, len(body), chunk_size):
        await adapter(
            {
                "type": "http.response.body",
                "body": body[offset : offset + chunk_size],
                "more_body": True,
            }
        )
    await adapter({"type": "http.response.body", "body": b"", "more_body": False})


def _body(messages):
    return b"".join(message.get("body", b"") for message in messages)


@pytest.mark.parametrize("chunk_size", [1, 7, 999])
@pytest.mark.parametrize("code", [-32700, -32600, -32601, -32602, -32603, -32042])
async def test_fragmented_json_error_preserves_id_code_metadata_and_length(
    chunk_size, code
):
    emitted = []

    async def send(message):
        emitted.append(message)

    adapter = SafeMcpSend(send)
    body = _error_payload(code)
    await adapter(
        {
            "type": "http.response.start",
            "status": 400,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ],
        }
    )
    assert not emitted
    await _send_chunks(adapter, body, chunk_size)
    safe = _body(emitted)
    value = json.loads(safe)
    assert value["id"] == 19 and value["error"]["code"] == code
    assert value["_meta"] == {"safe": True}
    assert _EXPLICIT.encode() not in safe and "data" not in value["error"]
    assert int(dict(emitted[0]["headers"])[b"content-length"]) == len(safe)


@pytest.mark.parametrize("ending", [b"\n", b"\r\n"])
@pytest.mark.parametrize("chunk_size", [1, 7, 999])
async def test_fragmented_sse_error_and_success_frames_are_separate(ending, chunk_size):
    emitted = []

    async def send(message):
        emitted.append(message)

    adapter = SafeMcpSend(send)
    await adapter(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [
                (b"content-type", b"text/event-stream"),
                (b"content-length", b"9999"),
            ],
        }
    )
    data = ending.join(b"data: " + line for line in _error_payload().splitlines())
    error = b"event: message" + ending + b"id: 81" + ending + data + ending * 2
    success = (
        b'data: {"jsonrpc":"2.0","id":22,"result":{"value":"unchanged"}}' + ending * 2
    )
    await _send_chunks(adapter, error + success, chunk_size)
    output = _body(emitted)
    assert _EXPLICIT.encode() not in output
    assert b"id: 81" + ending in output and success in output
    assert b'"code":-32602' in output and b'"id":19' in output
    assert b"content-length" not in dict(emitted[0]["headers"])
    assert emitted[-1]["more_body"] is False


async def test_json_success_result_is_byte_for_byte_unchanged():
    emitted = []

    async def send(message):
        emitted.append(message)

    body = b'{ "jsonrpc": "2.0", "id": 9, "result": {"error":"nested, unchanged"}}\n'
    start = {
        "type": "http.response.start",
        "status": 200,
        "headers": [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
        ],
    }
    adapter = SafeMcpSend(send)
    await adapter(start)
    await _send_chunks(adapter, body, 1)
    assert emitted[0] == start
    assert _body(emitted) == body


def _configure_security(player, host):
    security = TransportSecuritySettings(
        allowed_hosts=[host], allowed_origins=[f"https://{host}"]
    )
    player.mcp = McpServer(player.access, security=security)
    player.app = create_app(
        player.config,
        AppExtensions(
            create_player_router(player.mcp), player.mcp, player.mcp.lifespan
        ),
    )
    security.allowed_hosts.append("evil.invalid")


async def test_concurrent_instances_keep_secrets_policies_and_sdk_logging_isolated(
    player, tmp_path, caplog
):
    path = tmp_path / "second"
    path.mkdir()
    other = PlayerHarness(path)
    sdk_logger = logging.getLogger("mcp.server.transport_security")
    before = (sdk_logger.level, tuple(sdk_logger.filters), tuple(sdk_logger.handlers))
    _configure_security(player, "alpha.local")
    _configure_security(other, "beta.local")
    try:
        async with clients(player) as left, clients(other) as right:
            rejected = await asyncio.gather(
                left.post("/mcp", json={}, headers={"Host": other.tokens[0]}),
                right.post("/mcp/", json={}, headers={"Host": player.tokens[0]}),
            )
            assert all(result.status_code == 421 for result in rejected)
            assert all(
                token not in caplog.text for token in (*player.tokens, *other.tokens)
            )
            assert (
                await left.post("/mcp", json={}, headers={"Host": "evil.invalid"})
            ).status_code == 421
            left.headers.update(
                {"Host": "alpha.local", "Origin": "https://alpha.local"}
            )
            right.headers.update({"Host": "beta.local", "Origin": "https://beta.local"})
            async with (
                _official(left, "/mcp", "legacy") as first,
                _official(right, "/mcp/", "modern") as second,
            ):
                result = await asyncio.gather(first.list_tools(), second.list_tools())
                assert all(len(listing.tools) == 5 for listing in result)
    finally:
        other.close()
    assert before == (
        sdk_logger.level,
        tuple(sdk_logger.filters),
        tuple(sdk_logger.handlers),
    )


@pytest.mark.parametrize("path", ["/mcp", "/mcp/"])
async def test_content_type_rejection_keeps_sdk_priority_without_header_leak(
    player, path, caplog
):
    async with clients(player) as client:
        response = await client.post(
            path,
            content=b"{}",
            headers={"Host": _EXPLICIT, "Content-Type": "text/plain"},
        )
        assert response.status_code == 400
        assert _EXPLICIT not in response.text and _EXPLICIT not in caplog.text


async def test_incomplete_sse_error_and_transport_failure_end_without_secret(caplog):
    emitted = []

    async def send(message):
        emitted.append(message)

    async def receive():
        return {"type": "http.disconnect"}

    adapter = SafeMcpSend(send)
    await adapter(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [(b"content-type", b"text/event-stream")],
        }
    )
    await adapter(
        {
            "type": "http.response.body",
            "body": b"data: " + _error_payload(),
            "more_body": True,
        }
    )
    await adapter.failed({"type": "http"}, receive)
    assert _EXPLICIT.encode() not in _body(emitted)
    assert _EXPLICIT not in caplog.text and "MCP transport failed" in caplog.text
    assert emitted[-1]["more_body"] is False


async def test_malformed_host_never_enters_url_parser_before_safe_rejection(
    player, caplog
):
    async with clients(player) as client:
        result = await client.post("/mcp", json={}, headers={"Host": "[" + _EXPLICIT})
        assert result.status_code == 421
        assert _EXPLICIT not in result.text and _EXPLICIT not in caplog.text
