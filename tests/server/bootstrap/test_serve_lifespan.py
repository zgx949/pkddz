"""C 准入/排干、取消重试与真实 MCP 组合生命周期。"""

import asyncio

import httpx2
import pytest
from tests.server.bootstrap.serve_support import REFEREE, fixture_manifest
from tests.tournament.test_existing_database import lease_process

from pkddz.server.bootstrap.serve_config import load_manifest
from pkddz.server.bootstrap.serve_lifespan import ServeShutdownError, ServeShutdownGate
from pkddz.server.serve import create_serve_app


class PendingRequest:
    """门控真实 ASGI 请求时点，不模拟网络成功或修改计数。"""

    def __init__(self):
        """创建可自然释放的事件门，不引入真实 sleep。"""
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.scopes = []

    async def __call__(self, scope, receive, send):
        """保存准入事实，放行后真实发送完整 HTTP 响应。"""
        del receive
        self.scopes.append(scope)
        self.entered.set()
        await self.release.wait()
        if scope["type"] == "http":
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"done"})


async def test_gate_blocks_new_http_mcp_ws_and_retains_admitted_request():
    inner = PendingRequest()
    gate = ServeShutdownGate(inner)
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(gate), base_url="http://localhost"
    ) as client:
        task = asyncio.create_task(client.get("/mcp"))
        await inner.entered.wait()
        assert gate.in_flight == 1 and not gate.is_drained
        gate.begin_shutdown()
        assert not await gate.wait_drained(0)
        response = await client.get("/player/tools")
        assert response.status_code == 503
        assert response.json() == {"detail": "Server shutting down"}
        messages = []

        async def send(message):
            messages.append(message)

        await gate({"type": "websocket"}, None, send)
        assert messages == [{"type": "websocket.close", "code": 1008}]
        assert not task.done()
        inner.release.set()
        assert (await task).status_code == 200
        assert gate.is_drained and gate.in_flight == 0


async def test_websocket_and_lifespan_transparent_without_permanent_http_count():
    inner = PendingRequest()
    gate = ServeShutdownGate(inner)
    websocket = asyncio.create_task(gate({"type": "websocket"}, None, None))
    await inner.entered.wait()
    assert gate.is_drained
    gate.begin_shutdown()
    inner.release.set()
    await websocket
    await gate({"type": "lifespan"}, None, None)
    assert [scope["type"] for scope in inner.scopes] == ["websocket", "lifespan"]


async def test_cancelled_drain_does_not_cancel_request_and_can_retry():
    inner = PendingRequest()
    gate = ServeShutdownGate(inner)
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(gate), base_url="http://localhost"
    ) as client:
        request = asyncio.create_task(client.get("/"))
        await inner.entered.wait()
        waiting = asyncio.create_task(gate.wait_drained(5))
        waiting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiting
        assert not request.done() and not gate.is_drained
        inner.release.set()
        await request
        assert await gate.wait_drained(5)


async def test_composed_close_timeout_retains_actual_connection_lease_then_retries(
    tmp_path,
):
    path, _ = fixture_manifest(tmp_path)
    bundle = create_serve_app(load_manifest(path), REFEREE)
    await bundle.start()
    inner = PendingRequest()
    bundle.inner.add_api_route("/pending", pending_endpoint(inner))
    context = bundle.inner.router.lifespan_context(bundle.inner)
    await context.__aenter__()
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(bundle.app), base_url="http://localhost"
    ) as client:
        request = asyncio.create_task(client.get("/pending"))
        await inner.entered.wait()
        assert not await bundle.app.wait_drained(0)
        with pytest.raises(ServeShutdownError):
            await context.__aexit__(None, None, None)
        assert (
            bundle.registry.database.connection.execute("SELECT 1").fetchone()[0] == 1
        )
        assert (
            await lease_process(tmp_path / "facts.sqlite")
        ).stdout.strip() == "blocked"
        assert not request.done()
        assert (await client.get("/")).status_code == 503
        inner.release.set()
        await request
    await asyncio.gather(bundle.close(), bundle.close())
    assert (await lease_process(tmp_path / "facts.sqlite")).stdout.strip() == "acquired"


async def test_lifespan_startup_cancel_closes_owned_connection_and_lease(tmp_path):
    path, _ = fixture_manifest(tmp_path)
    bundle = create_serve_app(load_manifest(path), REFEREE)
    await bundle.start()
    context = bundle.inner.router.lifespan_context(bundle.inner)
    entered = asyncio.Event()

    async def start():
        entered.set()
        await context.__aenter__()

    task = asyncio.create_task(start())
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await bundle.close()
    assert (await lease_process(tmp_path / "facts.sqlite")).stdout.strip() == "acquired"


def pending_endpoint(inner):
    async def endpoint():
        inner.entered.set()
        await inner.release.wait()
        return {"done": True}

    return endpoint


async def test_closed_before_startup_cannot_create_orphan_mcp_owner(tmp_path):
    path, _ = fixture_manifest(tmp_path)
    bundle = create_serve_app(load_manifest(path), REFEREE)
    await bundle.start()
    await bundle.close()
    with pytest.raises(ServeShutdownError, match="closed"):
        async with bundle.inner.router.lifespan_context(bundle.inner):
            raise AssertionError("Closed bundle must reject startup")
    await bundle.close()
    assert (await lease_process(tmp_path / "facts.sqlite")).stdout.strip() == "acquired"
