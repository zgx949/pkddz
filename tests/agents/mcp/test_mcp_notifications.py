"""N1：未知通知/请求的 DEBUG/默认诊断、正常通知及实际关联保持。"""

import asyncio
import logging

import httpx2
import pytest
from mcp import types
from tests.agents.mcp.mcp_notification_support import (
    TRANSPORTS,
    diagnostic_level,
    free_game,
    logger_state,
    official,
    player_at,
    protocol_headers,
    request_template,
    secret_from,
    server_log,
)
from tests.server.http.player_support import clients, loopback


@pytest.fixture
def player(tmp_path):
    instance = player_at(tmp_path)
    yield instance
    instance.close()


@pytest.mark.parametrize("transport", TRANSPORTS)
@pytest.mark.parametrize("level", [logging.WARNING, logging.DEBUG])
@pytest.mark.parametrize("source", ["plain", 0, 1, 2, 3, 4])
async def test_unknown_notification_acknowledged_without_diagnostic_secret(
    player, transport, level, source, caplog
):
    path, version = transport
    diagnostic_level(caplog, level)
    before = logger_state()
    secret = secret_from(player, source)
    async with clients(player) as client, official(client, path, version) as session:
        assert len((await session.list_tools()).tools) == 5
        response = await client.post(
            path,
            headers=protocol_headers(version),
            json={
                "jsonrpc": "2.0",
                "method": "custom/" + secret,
                "params": {"value": secret},
            },
        )
        assert response.status_code == 202 and response.content == b""
        assert secret not in server_log(caplog)
    assert before == logger_state()
    free_game(player)


@pytest.mark.parametrize("transport", TRANSPORTS)
@pytest.mark.parametrize("source", ["plain", 0, 1, 2, 3, 4])
async def test_id_bearing_unknown_request_remains_correlated_error(
    player, transport, source, caplog
):
    path, version = transport
    diagnostic_level(caplog, logging.DEBUG)
    secret = secret_from(player, source)
    async with clients(player) as client, official(client, path, version) as session:
        headers, body = await request_template(client, session)
        body.update(id="stable-request-id", method="custom/" + secret)
        if "mcp-method" in headers:
            headers["mcp-method"] = body["method"]
        response = await client.post(path, headers=headers, json=body)
        expected = 200
        if version == "modern":
            expected = 404
        assert response.status_code == expected
        assert response.json()["id"] == "stable-request-id"
        assert response.json()["error"]["code"] == -32601
        assert secret not in response.text and secret not in server_log(caplog)
    free_game(player)


@pytest.mark.parametrize("transport", TRANSPORTS)
@pytest.mark.parametrize(
    "name,arguments,model",
    [
        ("notifications/initialized", {}, types.NotificationParams),
        (
            "notifications/progress",
            {"progressToken": "progress-id", "progress": 1},
            types.ProgressNotificationParams,
        ),
        (
            "notifications/cancelled",
            {"requestId": "active-request", "reason": "synthetic"},
            types.CancelledNotificationParams,
        ),
        ("notifications/roots/list_changed", {}, types.NotificationParams),
        ("custom/registered", {}, types.NotificationParams),
    ],
)
async def test_standard_and_registered_notifications_delegate_to_sdk(
    player, transport, name, arguments, model
):
    path, version = transport
    observed = []
    called = asyncio.Event()

    async def handler(context, params):
        observed.append(
            (
                context.method,
                params.model_dump(mode="json", by_alias=True, exclude_none=True),
            )
        )
        called.set()

    player.mcp.server.add_notification_handler(name, model, handler)
    async with clients(player) as client:
        response = await client.post(
            path,
            headers=protocol_headers(version),
            json={"jsonrpc": "2.0", "method": name, "params": arguments},
        )
        assert response.status_code == 202
        if version == "legacy":
            await asyncio.wait_for(called.wait(), 1)
            assert observed == [(name, arguments)]
        else:
            assert not observed
    free_game(player)


@pytest.mark.parametrize("transport", TRANSPORTS)
async def test_registered_request_is_never_reinterpreted_as_notification(
    player, transport
):
    path, version = transport
    observed = []

    async def handler(context, params):
        observed.append((context.request_id, params.model_dump(exclude_none=True)))
        return types.EmptyResult()

    player.mcp.server.add_request_handler(
        "custom/registered-request", types.RequestParams, handler
    )
    async with clients(player) as client, official(client, path, version) as session:
        headers, body = await request_template(client, session)
        body.update(id=193, method="custom/registered-request")
        if "mcp-method" in headers:
            headers["mcp-method"] = body["method"]
        response = await client.post(path, headers=headers, json=body)
        assert response.status_code == 200 and response.json()["id"] == 193
        assert "error" not in response.json() and observed[0][0] == 193
    free_game(player)


@pytest.mark.parametrize("version", ["legacy", "modern"])
async def test_official_tcp_notification_followed_by_all_five_tools(
    player, version, caplog
):
    diagnostic_level(caplog, logging.DEBUG)
    async with (
        loopback(player) as url,
        httpx2.AsyncClient(
            base_url=url, headers=player.auth(), trust_env=False
        ) as client,
        official(client, "/mcp", version) as session,
    ):
        secret = secret_from(player, 4)
        response = await client.post(
            "/mcp",
            headers=protocol_headers(version),
            json={"jsonrpc": "2.0", "method": secret, "params": {}},
        )
        assert response.status_code == 202
        free_game(player)
        calls = [
            ("get_rules", {}),
            ("get_observation", {}),
            ("list_legal_actions", {}),
            ("get_card_counter", {}),
            (
                "submit_action",
                {"turn_id": 1, "request_id": "tcp-after-notify", "cards": "3"},
            ),
        ]
        results = []
        for name, arguments in calls:
            results.append(
                (await session.call_tool(name, arguments)).structured_content
            )
        assert results[1]["my_seat"] == 0 and results[-1]["ok"] is True
    assert secret not in server_log(caplog) and not player.table.tools.lock.locked()
