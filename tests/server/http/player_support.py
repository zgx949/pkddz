"""T22 真实 SQLite/GameEngine/T11/T24 工厂组装；只用合成凭证与注入时钟。"""

import asyncio
import socket
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import httpx2
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from tests.agents.tooling.tool_support import Accounts, Table
from tests.server.director.referee_support import harness

from pkddz.agents import PlayerTools
from pkddz.agents.mcp.mcp_access import PlayerAccess, PlayerAccessConfig
from pkddz.agents.mcp_server import McpServer
from pkddz.engine import GameEngine, Seat
from pkddz.server import AppExtensions, create_app
from pkddz.server.http.player_api import create_player_router
from pkddz.store import open_database


class UtcClock:
    """凭证 UTC 时钟，与引擎单调时钟分别注入。"""

    def __init__(self):
        """从固定 UTC 时刻开始。"""
        self.now = datetime(2026, 11, 28, tzinfo=UTC)

    def __call__(self):
        """返回受控 UTC 时间。"""
        return self.now


class PlayerHarness:
    """三个 seat 与 HTTP/MCP 共用唯一真实 Table，配置沿用 T24 夹具。"""

    def __init__(self, path, *, hands=None):
        """创建本机资源；不访问模型、环境凭证或外部服务。"""
        template = harness(path)
        self.path = path / "player.sqlite"
        if hands is None:
            self.table = Table(self.path)
        else:
            self.table = Table(self.path, hands=hands)
        self.clock = UtcClock()
        self.config = replace(
            template.config,
            referee=replace(template.config.referee, database=self.path),
        )
        self.lookups = []
        self._configure()
        expiry = self.clock.now + timedelta(hours=1)
        self.tokens = tuple(self.access.issue("game", seat, expiry) for seat in Seat)

    def _configure(self):
        self.access = PlayerAccess(
            PlayerAccessConfig(
                self.table.connection,
                self.runtime,
                self.clock,
                (self.config.auth.token,),
            )
        )
        self.mcp = McpServer(self.access)
        self.app = create_app(
            self.config,
            AppExtensions(create_player_router(self.mcp), self.mcp, self.mcp.lifespan),
        )

    def runtime(self, game_id, seat):
        """只返回可信 registry 的既有会话，不接受玩家自报身份。"""
        self.lookups.append((game_id, seat))
        if game_id != "game":
            raise LookupError("Synthetic unknown game")
        return self.table.sessions[seat]

    def auth(self, seat=0):
        """生成本机合成 bearer header。"""
        return {"Authorization": f"Bearer {self.tokens[seat]}"}

    def reopen(self):
        """模拟可信组装层重启，恢复原账户余额与 schema 失败事实。"""
        initial = self.table.tools.turn_budget().snapshot()
        self.table.close()
        replacement = Accounts(self.table.clock, initial)
        self.table.connection = open_database(self.path)
        self.table.accounts = replacement
        restore_runtime(self.table)
        self._configure()

    def close(self):
        """测试拥有 DB；网络 lifespan 不释放共享游戏运行时。"""
        self.table.close()


@asynccontextmanager
async def clients(instance):
    async with (
        instance.app.router.lifespan_context(instance.app),
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=instance.app),
            base_url="http://127.0.0.1",
            headers=instance.auth(),
            trust_env=False,
        ) as client,
    ):
        yield client


@asynccontextmanager
async def mcp_client(client, url="http://127.0.0.1/mcp"):
    async with (
        streamable_http_client(url, http_client=client) as streams,
        ClientSession(*streams) as session,
    ):
        initialized = await session.initialize()
        assert initialized.server_info.name == "pkddz-player"
        yield session


class ReadyServer(uvicorn.Server):
    """用启动事件避免测试 sleep 或端口轮询。"""

    def __init__(self, config):
        """建立启动通知。"""
        super().__init__(config)
        self.ready = asyncio.Event()

    async def startup(self, sockets=None):
        """真实 uvicorn 启动完毕后通知测试。"""
        await super().startup(sockets)
        self.ready.set()


@asynccontextmanager
async def loopback(instance):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        config = uvicorn.Config(instance.app, log_level="critical", access_log=False)
        server = ReadyServer(config)
        serving = asyncio.create_task(server.serve(sockets=[listener]))
        await asyncio.wait_for(server.ready.wait(), 5)
        url = f"http://127.0.0.1:{listener.getsockname()[1]}"
        try:
            yield url
        finally:
            server.should_exit = True
            await asyncio.wait_for(serving, 5)


def restore_runtime(table):
    table.engine = GameEngine(table.connection, "game", table.accounts.context)
    table.tools = PlayerTools(table.connection, table.engine, table.accounts.budget_for)
    table.sessions = tuple(table.tools.session(seat) for seat in Seat)
