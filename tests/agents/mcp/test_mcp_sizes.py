"""N2：真实 manager 的 Unicode/编码/限额原生对照，及官方 TCP 后续调用。"""

import json
import logging

import httpx2
import pytest
from mcp import types
from tests.agents.mcp.mcp_notification_support import (
    TRANSPORTS,
    diagnostic_level,
    free_game,
    official,
    player_at,
    server_log,
)
from tests.agents.mcp.mcp_size_support import compare_wire, size_clients, size_request
from tests.agents.mcp.test_mcp_json import ENCODINGS
from tests.server.http.player_support import loopback


@pytest.fixture
def player(tmp_path):
    instance = player_at(tmp_path)
    yield instance
    instance.close()


@pytest.mark.parametrize("transport", TRANSPORTS)
@pytest.mark.parametrize("kind", ["notification", "request"])
@pytest.mark.parametrize("method", ["", "x", "unknown/" + "u" * 4000])
@pytest.mark.parametrize("delta", [-1, 0, 1])
async def test_original_wire_limit_not_normalized_length(
    player, transport, kind, method, delta
):
    limit = player.mcp.manager.max_request_body_size
    assert limit == 4 * 1024 * 1024
    async with size_clients(player) as pair:
        headers, body = await size_request(pair[0], transport, kind, method)
        body["params"]["text"] = "界🌿" * 100000
        raw = json.dumps(body, ensure_ascii=False).encode()
        raw += b" " * (limit + delta - len(raw))
        assert len(raw) == limit + delta
        response = await compare_wire(pair, transport, headers, raw)
        if delta == 1:
            assert response.status_code == 413
        else:
            assert response.status_code in (200, 202, 404)
    free_game(player)


@pytest.mark.parametrize("transport", TRANSPORTS)
@pytest.mark.parametrize("kind", ["notification", "request"])
@pytest.mark.parametrize("encoding", ENCODINGS)
async def test_unicode_wire_encodings_follow_installed_sdk(
    player, transport, kind, encoding
):
    async with size_clients(player) as pair:
        headers, body = await size_request(pair[0], transport, kind, "unknown/encoded")
        body["params"]["text"] = "é雪😀\u0000\n" * 4000
        body["params"]["nested"] = {"method": "untouched", "v": [1, True, None]}
        if kind == "request":
            body["id"] = "关联😀" * 1000
        raw = json.dumps(body, ensure_ascii=False).encode(encoding)
        response = await compare_wire(pair, transport, headers, raw)
        if transport[1] == "legacy" and encoding != "utf-8":
            # pydantic_core的原生legacy解析器拒绝非UTF8；不是新增支持承诺。
            assert response.status_code == 400
        else:
            assert response.status_code in (200, 202, 404)
    free_game(player)


@pytest.mark.parametrize("transport", TRANSPORTS)
@pytest.mark.parametrize("kind", ["notification", "request"])
@pytest.mark.parametrize(
    "spelling", ["escaped", "mixed", "escaped-surrogate", "raw-surrogate"]
)
async def test_escaped_mixed_and_surrogate_values_match_native(
    player, transport, kind, spelling
):
    async with size_clients(player) as pair:
        headers, body = await size_request(pair[0], transport, kind, "x")
        body["params"]["text"] = "é雪😀\u0000\n" * 10000
        raw = json.dumps(body).encode()
        if spelling == "mixed":
            raw = raw.replace(b"\\u96ea", "雪".encode())
        elif spelling == "escaped-surrogate":
            body["params"]["isolated"] = "\ud800"
            raw = json.dumps(body).encode()
        elif spelling == "raw-surrogate":
            body["params"]["isolated"] = "\ud800"
            raw = json.dumps(body, ensure_ascii=False).encode("utf-8", "surrogatepass")
        await compare_wire(pair, transport, headers, raw)
    free_game(player)


@pytest.mark.parametrize("transport", TRANSPORTS)
@pytest.mark.parametrize("kind", ["notification", "request"])
@pytest.mark.parametrize("spelling", ["escaped", "mixed", "long-id"])
async def test_exact_limit_escaped_values_and_large_request_id(
    player, transport, kind, spelling
):
    async with size_clients(player) as pair:
        headers, body = await size_request(pair[0], transport, kind, "x")
        body["params"]["text"] = "é雪😀\u0000\n" * 20000
        if spelling == "long-id" and kind == "request":
            body["id"] = "long-id-" + "é雪😀" * 100000
        raw = json.dumps(body).encode()
        if spelling == "mixed":
            raw = raw.replace(b"\\u96ea", "雪".encode())
        raw += b" " * (player.mcp.manager.max_request_body_size - len(raw))
        assert len(raw) == player.mcp.manager.max_request_body_size
        response = await compare_wire(pair, transport, headers, raw)
        assert response.status_code in (200, 202, 404)
        if kind == "request":
            assert response.json()["id"] == body["id"]
    free_game(player)


@pytest.mark.parametrize("transport", TRANSPORTS)
async def test_duplicate_and_escaped_root_method_retains_native_selection(
    player, transport
):
    async with size_clients(player) as pair:
        headers, body = await size_request(pair[0], transport, "request", "x")
        body["params"]["nested"] = {"method": "tools/call", "text": "雪😀"}
        raw = json.dumps(body, ensure_ascii=False).encode()
        raw = raw.replace(b'"method": "x"', b'"method":"tools/call","m\\u0065thod":"x"')
        response = await compare_wire(pair, transport, headers, raw)
        assert response.json()["error"]["code"] == -32601
    free_game(player)


@pytest.mark.parametrize(
    "version", [None, "2025-03-26", "2025-11-25", "2026-07-28", "unknown-version"]
)
@pytest.mark.parametrize(
    "media", ["application/json", "application/json; charset=utf-8", "text/plain"]
)
async def test_short_method_media_and_version_policy_stays_native(
    player, version, media
):
    transport = ("/mcp", "modern")
    async with size_clients(player) as pair:
        headers, body = await size_request(pair[0], transport, "request", "x")
        headers["content-type"] = media
        headers.pop("mcp-protocol-version", None)
        if version is not None:
            headers["mcp-protocol-version"] = version
        body["params"]["text"] = "𠮷🦊" * 400000
        raw = json.dumps(body, ensure_ascii=False).encode()
        await compare_wire(pair, transport, headers, raw)
    free_game(player)


@pytest.mark.parametrize("transport", TRANSPORTS)
async def test_short_diagnostic_label_avoids_registered_handlers(player, transport):
    called = []

    async def handler(context, _params):
        called.append(context.method)
        return types.EmptyResult()

    player.mcp.server.add_request_handler("_", types.RequestParams, handler)
    player.mcp.server.add_notification_handler("a", types.NotificationParams, handler)
    async with size_clients(player) as pair:
        headers, body = await size_request(pair[0], transport, "request", "x")
        raw = json.dumps(body).encode()
        raw += b" " * (player.mcp.manager.max_request_body_size - len(raw))
        await compare_wire(pair, transport, headers, raw)
    assert not called
    free_game(player)


@pytest.mark.parametrize("transport", TRANSPORTS)
async def test_fragmented_limit_retains_native_behavior(player, transport):
    async with size_clients(player) as pair:
        headers, body = await size_request(pair[0], transport, "notification", "x")
        body["params"]["text"] = "界🌿" * 300000
        raw = json.dumps(body, ensure_ascii=False).encode()
        raw += b" " * (player.mcp.manager.max_request_body_size - len(raw))

        async def chunks():
            for start in range(0, len(raw), 65537):
                yield raw[start : start + 65537]

        expected = await pair[1].post(transport[0], headers=headers, content=chunks())
        result = await pair[0].post(transport[0], headers=headers, content=chunks())
        assert result.status_code == expected.status_code == 202
    free_game(player)


@pytest.mark.parametrize("transport", TRANSPORTS)
async def test_tcp_large_utf8_keeps_unknown_semantics_and_later_tools(
    player, transport, caplog
):
    path, version = transport
    diagnostic_level(caplog, logging.DEBUG)
    async with (
        loopback(player) as url,
        httpx2.AsyncClient(
            base_url=url, headers=player.auth(), trust_env=False
        ) as client,
        official(client, path, version) as session,
    ):
        headers, body = await size_request(client, transport, "request", "x")
        body["params"]["text"] = "雪😀" * 500000
        raw = json.dumps(body, ensure_ascii=False).encode()
        response = await client.post(path, headers=headers, content=raw)
        assert response.status_code in (200, 404)
        assert response.json()["id"] == body["id"]
        assert response.json()["error"]["code"] == -32601
        free_game(player)
        assert len((await session.list_tools()).tools) == 5
        rules = await session.call_tool("get_rules", {})
        assert not rules.is_error
    assert "雪😀" not in server_log(caplog)


@pytest.mark.parametrize("path", ["/mcp", "/mcp/"])
@pytest.mark.parametrize("method", ["x", "雪", "unregistered/" + "u" * 40])
@pytest.mark.parametrize("order", ["alias-only", "matched-first", "mismatched-first"])
async def test_diagnostic_alias_never_repairs_original_routing_mismatch(
    player, path, method, order
):
    transport = (path, "modern")
    label = "_"
    if len(method) > 23:
        label = "pkddz/unsupported-method"
    async with size_clients(player) as pair:
        headers, body = await size_request(pair[0], transport, "request", method)
        headers.pop("mcp-method", None)
        routing = [("mcp-method", label)]
        # 原始非ASCII method无可匹配的HTTP头，仍对照原生缺省/不匹配策略。
        if order == "matched-first" and method.isascii():
            routing.insert(0, ("mcp-method", method))
        elif order == "mismatched-first" and method.isascii():
            routing.append(("mcp-method", method))
        raw = json.dumps(body, ensure_ascii=False).encode()
        raw += b" " * (player.mcp.manager.max_request_body_size - len(raw))
        await compare_wire(pair, transport, [*headers.items(), *routing], raw)
    free_game(player)
