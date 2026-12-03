"""N1 对照锁定 SDK 的封套/媒体类型/限额，以及分片和并发实例。"""

import asyncio
import json
import logging

import httpx2
import pytest
from tests.agents.mcp.mcp_notification_support import (
    ACCEPT,
    TRANSPORTS,
    diagnostic_level,
    free_game,
    official,
    player_at,
    protocol_headers,
    request_template,
    secret_from,
    server_log,
)
from tests.server.http.player_support import clients


@pytest.fixture
def player(tmp_path):
    instance = player_at(tmp_path)
    yield instance
    instance.close()


_SHAPES = [
    {"jsonrpc": "bad", "method": "custom/ordinary", "params": {}},
    {"jsonrpc": "2.0", "method": 7, "params": {}},
    {"jsonrpc": "2.0", "method": "custom/ordinary", "params": "invalid"},
    {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": "invalid"},
    {"jsonrpc": "2.0", "method": "custom/ordinary", "id": "request-id", "params": {}},
    {"jsonrpc": "2.0", "method": "custom/ordinary", "id": None, "params": {}},
    {"jsonrpc": "2.0", "id": 7, "result": {}},
    {"jsonrpc": "2.0", "id": 7, "error": {"code": -32603, "message": "ordinary"}},
    [],
    {"jsonrpc": "2.0", "id": 7, "method": None, "result": {}},
]


def _wire(response):
    value = {
        "status": response.status_code,
        "content-type": response.headers.get("content-type"),
    }
    if response.content and "application/json" in response.headers.get(
        "content-type", ""
    ):
        body = response.json()
        value["id"] = body.get("id")
        value["code"] = body.get("error", {}).get("code")
    elif response.content:
        value["body"] = response.text
    return value


@pytest.mark.parametrize("transport", TRANSPORTS)
@pytest.mark.parametrize("body", _SHAPES)
async def test_malformed_and_id_bearing_envelopes_match_official_manager(
    player, transport, body
):
    path, version = transport
    async with (
        clients(player) as guarded,
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=player.mcp.manager.handle_request),
            base_url="http://127.0.0.1",
            headers=player.auth(),
            trust_env=False,
        ) as native,
    ):
        expected = await native.post(path, headers=protocol_headers(version), json=body)
        result = await guarded.post(path, headers=protocol_headers(version), json=body)
        assert _wire(result) == _wire(expected)
    free_game(player)


@pytest.mark.parametrize(
    "content_type",
    [
        "application/json",
        "Application/JSON",
        "application/jsonx",
        "application/json; charset=utf-8",
        "application/json, text/plain",
        "text/plain",
    ],
)
@pytest.mark.parametrize("accept", ["application/json", "text/event-stream", "*/*"])
async def test_unsolicited_response_accept_and_content_type_match_sdk(
    player, content_type, accept
):
    headers = {"Content-Type": content_type, "Accept": accept}
    body = {"jsonrpc": "2.0", "id": 9, "result": {}}
    async with (
        clients(player) as guarded,
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=player.mcp.manager.handle_request),
            base_url="http://127.0.0.1",
            headers=player.auth(),
            trust_env=False,
        ) as native,
    ):
        expected = await native.post("/mcp", headers=headers, json=body)
        result = await guarded.post("/mcp", headers=headers, json=body)
        assert _wire(result) == _wire(expected)
    free_game(player)


@pytest.mark.parametrize("transport", TRANSPORTS)
@pytest.mark.parametrize("source", range(5))
async def test_posted_response_secret_id_never_reaches_debug_dispatcher(
    player, transport, source, caplog
):
    path, version = transport
    diagnostic_level(caplog, logging.DEBUG)
    secret = secret_from(player, source)
    async with clients(player) as client:
        response = await client.post(
            path,
            headers=protocol_headers(version),
            json={"jsonrpc": "2.0", "id": secret, "result": {"private": secret}},
        )
        expected = 202
        if version == "modern":
            expected = 400
        assert response.status_code == expected
        assert secret not in server_log(caplog) and secret not in response.text
    free_game(player)


@pytest.mark.parametrize("transport", TRANSPORTS)
async def test_fragmented_notification_and_interrupted_body_are_free(
    player, transport, caplog
):
    path, version = transport
    diagnostic_level(caplog, logging.DEBUG)
    secret = secret_from(player, 4)
    body = json.dumps({"jsonrpc": "2.0", "method": secret, "params": {}}).encode()
    reached = asyncio.Event()
    waiting = asyncio.Event()

    async def chunks():
        for value in body:
            yield bytes((value,))

    async def interrupted():
        yield body[:7]
        reached.set()
        await waiting.wait()

    async with clients(player) as client:
        headers = {**protocol_headers(version), "Content-Type": "application/json"}
        result = await client.post(path, headers=headers, content=chunks())
        assert result.status_code == 202
        pending = asyncio.create_task(
            client.post(path, headers=headers, content=interrupted())
        )
        await asyncio.wait_for(reached.wait(), 1)
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
        assert secret not in server_log(caplog)
    free_game(player)


async def test_official_body_limit_runs_before_diagnostic_preprocessing(player):
    async with clients(player) as client:
        result = await client.post(
            "/mcp",
            headers=ACCEPT,
            content=b"x" * (player.mcp.manager.max_request_body_size + 1),
        )
        assert result.status_code == 413
    free_game(player)


async def test_concurrent_instances_do_not_share_diagnostic_payloads(
    player, tmp_path, caplog
):
    path = tmp_path / "second"
    path.mkdir()
    other = player_at(path)
    diagnostic_level(caplog, logging.DEBUG)
    try:
        async with clients(player) as first, clients(other) as second:
            responses = await asyncio.gather(
                first.post(
                    "/mcp",
                    headers=ACCEPT,
                    json={"jsonrpc": "2.0", "method": other.tokens[0], "params": {}},
                ),
                second.post(
                    "/mcp/",
                    headers=ACCEPT,
                    json={"jsonrpc": "2.0", "method": player.tokens[0], "params": {}},
                ),
            )
            assert all(response.status_code == 202 for response in responses)
            assert all(
                secret not in server_log(caplog)
                for secret in (*player.tokens, *other.tokens)
            )
        free_game(player)
        free_game(other)
    finally:
        other.close()


@pytest.mark.parametrize("matches", [True, False])
async def test_modern_routing_header_relation_matches_native_sdk(player, matches):
    async with (
        clients(player) as guarded,
        official(guarded, "/mcp", "modern") as session,
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=player.mcp.manager.handle_request),
            base_url="http://127.0.0.1",
            headers=player.auth(),
            trust_env=False,
        ) as native,
    ):
        headers, body = await request_template(guarded, session)
        body.update(id=89, method="custom/ordinary")
        headers["mcp-method"] = "custom/mismatched"
        if matches:
            headers["mcp-method"] = body["method"]
        expected = await native.post("/mcp", headers=headers, json=body)
        result = await guarded.post("/mcp", headers=headers, json=body)
        assert _wire(result) == _wire(expected)
    free_game(player)


@pytest.mark.parametrize("transport", TRANSPORTS)
async def test_escaped_unicode_keeps_native_parser_and_safe_diagnostic(
    player, transport, caplog
):
    path, version = transport
    diagnostic_level(caplog, logging.DEBUG)
    secret = secret_from(player, 4)
    body = json.dumps(
        {"jsonrpc": "2.0", "method": secret + "\ud800", "params": {}}
    ).encode()
    async with clients(player) as client:
        result = await client.post(
            path,
            headers={**protocol_headers(version), "Content-Type": "application/json"},
            content=body,
        )
        expected = 400
        if version == "modern":
            expected = 202
        assert result.status_code == expected
        assert secret not in result.text and secret not in server_log(caplog)
    free_game(player)
