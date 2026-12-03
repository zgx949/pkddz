"""server 关闭准入、外部请求有界排干与公开 Uvicorn 早停接线。"""

import asyncio
import logging
import socket
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from types import FrameType

import uvicorn
from fastapi import FastAPI
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from pkddz.agents import mcp_server
from pkddz.server.bootstrap.serve_hooks import CloseHooks
from pkddz.server.runtime.runtime_control import RuntimeController

_LOGGER = logging.getLogger(__name__)


class ServeShutdownError(RuntimeError):
    """停机未安全完成；调用方必须保留归属并返回非零。"""


class ServeShutdownGate:
    """实例外层 ASGI 门；计全部 HTTP/MCP，不计被动只读 WS。"""

    def __init__(self, inner_app: ASGIApp) -> None:
        """创建开放准入与已排干事件，不维护全局请求集合。"""
        self._inner = inner_app
        self._closing = False
        self._in_flight = 0
        self._drained = asyncio.Event()
        self._drained.set()
        self.drain_attempted = False
        self.drain_failed = False

    @property
    def is_drained(self) -> bool:
        """返回真实在途计数是否为零，不以超时结果替代当前事实。"""
        return self._in_flight == 0

    @property
    def in_flight(self) -> int:
        """只读当前全部已准入 HTTP/MCP 请求数量。"""
        return self._in_flight

    def begin_shutdown(self) -> None:
        """同步幂等封门；信号处理器可在首个 await 前调用。"""
        self._closing = True

    async def wait_drained(self, timeout: float) -> bool:
        """有界等请求自然退出；只取消事件等待，不取消业务 Task。"""
        self.drain_attempted = True
        try:
            await asyncio.wait_for(self._drained.wait(), timeout)
        except TimeoutError:
            self.drain_failed = True
            _LOGGER.error("Serve external request drain timed out")
            return False
        return self.is_drained

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """lifespan 透传；关闭态 HTTP503、WS 拒握手，计数总在 finally 归还。"""
        kind = scope["type"]
        if self._closing and kind in ("http", "websocket"):
            await self._reject(scope, receive, send)
            return
        if kind != "http":
            await self._inner(scope, receive, send)
            return
        self._in_flight += 1
        self._drained.clear()
        try:
            await self._inner(scope, receive, send)
        finally:
            self._in_flight -= 1
            if self.is_drained:
                self._drained.set()

    async def _reject(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        await JSONResponse({"detail": "Server shutting down"}, status_code=503)(
            scope, receive, send
        )


class ServeLifespan:
    """拥有唯一 MCP lifespan Task；取消关闭者不丢失 transport 收尾归属。"""

    def __init__(
        self,
        gate: ServeShutdownGate,
        mcp: mcp_server.McpServer,
        controller: RuntimeController,
        timeout: float,
        after_close: Callable[[], Awaitable[None]] | CloseHooks | None = None,
    ) -> None:
        """显式绑定门、公开 MCP scope 和唯一 controller。"""
        self._gate = gate
        self._mcp = mcp
        self._controller = controller
        self._timeout = timeout
        hooks = after_close
        if not isinstance(hooks, CloseHooks):
            hooks = CloseHooks(after_close=hooks)
        self._hooks = hooks
        self._after_close = hooks.after_close
        self._ready = asyncio.Event()
        self._stop = asyncio.Event()
        self._mcp_task: asyncio.Task[None] | None = None
        self._close_lock = asyncio.Lock()
        self._closed = False

    async def _run_mcp(self, app: FastAPI) -> None:
        # anyio manager 的 enter/exit 必须在同一 Task；独立 owner 保持此公开契约。
        try:
            async with self._mcp.lifespan(app):
                self._ready.set()
                await self._stop.wait()
        finally:
            self._ready.set()

    @asynccontextmanager
    async def lifespan(self, app: FastAPI) -> AsyncIterator[None]:
        """启动 MCP，退出时先封门/排干，再 MCP→controller→DB/lease。"""
        if self._closed or self._mcp_task is not None:
            raise ServeShutdownError("Serve lifespan already started or closed")
        self._mcp_task = asyncio.create_task(self._run_mcp(app))
        try:
            await self._ready.wait()
            if self._mcp_task.done():
                self._mcp_task.result()
            yield
        finally:
            await self.close()

    async def close(self) -> None:
        """取消、并发和重复关闭可重试；仍有外部写者时保留全部资源归属。"""
        self._gate.begin_shutdown()
        async with self._close_lock:
            if self._closed:
                return
            if not self._gate.drain_attempted:
                await self._gate.wait_drained(self._timeout)
            if not self._gate.is_drained:
                raise ServeShutdownError("Serve external requests still active")
            self._stop.set()
            await self._finish_mcp()
            if self._after_close is not None:
                await self._after_close()
            self._closed = True

    async def _finish_mcp(self) -> None:
        task = self._mcp_task
        if task is None:
            await self._close_runtime()
            return
        try:
            await asyncio.shield(task)
        finally:
            if task.done():
                await self._close_runtime()

    async def _close_runtime(self) -> None:
        """持续竞叫写者排干失败时绝不提前关闭 DB 或释放租约。"""
        if self._hooks.before_runtime_close is not None:
            await self._hooks.before_runtime_close()
        await self._controller.close()


class ServeUvicornServer(uvicorn.Server):
    """只覆写公开早停入口，在框架自身等待任务之前先排干外部请求。"""

    def __init__(
        self, config: uvicorn.Config, gate: ServeShutdownGate, timeout: float
    ) -> None:
        """要求 Uvicorn 自身优雅等待也有有限界，避免被动连接无限阻塞。"""
        super().__init__(config)
        self._gate = gate
        self._drain_timeout = timeout

    def handle_exit(self, sig: int, frame: FrameType | None) -> None:
        """信号瞬间封门，再交回 Uvicorn 公开退出协议。"""
        self._gate.begin_shutdown()
        super().handle_exit(sig, frame)

    async def shutdown(self, sockets: list[socket.socket] | None = None) -> None:
        """先有界自然排干，再让框架关连接及进入组合 lifespan。"""
        self._gate.begin_shutdown()
        await self._gate.wait_drained(self._drain_timeout)
        await super().shutdown(sockets)
