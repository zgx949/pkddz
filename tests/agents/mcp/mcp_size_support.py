"""N2 原生 manager 对照，共享真实 T24 app / PlayerTools，零模型调用。"""

from contextlib import asynccontextmanager

import httpx2
from tests.agents.mcp.mcp_notification_support import official, request_template
from tests.server.http.player_support import clients


@asynccontextmanager
async def size_clients(player):
    async with (
        clients(player) as guarded,
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=player.mcp.manager.handle_request),
            base_url="http://127.0.0.1",
            headers=player.auth(),
            trust_env=False,
        ) as native,
    ):
        yield guarded, native


async def size_request(client, transport, kind, method):
    path, version = transport
    async with official(client, path, version) as session:
        headers, body = await request_template(client, session)
    body.update(method=method, id="size-request-id")
    body.setdefault("params", {})
    if kind == "notification":
        body.pop("id")
    if "mcp-method" in headers:
        headers["mcp-method"] = method
    return headers, body


def wire(response):
    result = [response.status_code, response.headers.get("content-type")]
    if response.content and "application/json" in response.headers.get(
        "content-type", ""
    ):
        body = response.json()
        result.extend((body.get("jsonrpc"), body.get("id")))
        result.append(body.get("error", {}).get("code"))
    else:
        result.append(response.content)
    return result


async def compare_wire(clients_pair, transport, headers, raw):
    guarded, native = clients_pair
    path, _version = transport
    expected = await native.post(path, headers=headers, content=raw)
    actual = await guarded.post(path, headers=headers, content=raw)
    assert wire(actual) == wire(expected)
    return actual
