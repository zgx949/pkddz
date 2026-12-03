"""B2 正式 HTTP/MCP/WS 与真实 ShowTimelineSource 的单 app 装配。"""

from dataclasses import replace
from datetime import timedelta

from tests.agents.tooling.tool_support import Clock
from tests.server.director.referee_support import harness
from tests.server.http.player_support import UtcClock
from tests.server.http.show_media_support import LocalProvider, presentations
from tests.server.runtime.control_support import ControlHarness
from tests.server.runtime.runtime_support import seed, utc

from pkddz.agents.mcp.mcp_access import PlayerAccess, PlayerAccessConfig
from pkddz.agents.mcp_server import McpServer
from pkddz.engine import Seat
from pkddz.server import (
    AppExtensions,
    MediaRegistry,
    RuntimeRegistry,
    ShowTimelineSource,
    create_app,
)
from pkddz.server.http.player_api import create_player_router
from pkddz.tournament import open_track_database


class ProtocolHarness(ControlHarness):
    """所有 writer、控制与通知共享同一个 SQLite、registry、app/hub。"""

    def __init__(self, tmp_path, *, stop=None):
        """本地 PCM/假供应商/假时钟；无真实网络模型或凭证读取。"""
        template = harness(tmp_path)
        self.path = tmp_path / "controlled.sqlite"
        with open_track_database(self.path) as database:
            seed(database)
            seed(database, "other")
        self.clock = Clock()
        self.registry = RuntimeRegistry.open(self.path, self.clock, utc)
        self.configure_controller(None, stop)
        self.media = MediaRegistry(template.config.local.audio)
        self.voice = LocalProvider(template.config.local.audio)
        self.source = ShowTimelineSource(
            self.path, presentations, self.voice, self.media
        )
        self.config = replace(
            template.config,
            referee=replace(
                template.config.referee,
                database=self.path,
                control=self.controller.control,
                timeline=self.source,
            ),
            local=replace(
                template.config.local,
                media_registry=self.media,
                audio_hashes=frozenset(),
            ),
        )
        self.wall = UtcClock()
        self.create_protocol_app()

    def create_protocol_app(self):
        """只创建一次生产 app，PlayerAccess/MCP 与 after_commit 同 loop。"""
        self.access = PlayerAccess(
            PlayerAccessConfig(
                self.registry.database.connection,
                self.registry.session,
                self.wall,
                (self.config.auth.token,),
            )
        )
        self.mcp = McpServer(self.access)
        self.app = create_app(
            self.config,
            AppExtensions(
                create_player_router(self.mcp),
                self.mcp,
                self.mcp.lifespan,
                self.registry.bind_hub,
            ),
        )
        expiry = self.wall.now + timedelta(hours=1)
        self.tokens = tuple(self.access.issue("game", seat, expiry) for seat in Seat)
