"""B1 真实单主 registry、T22 HTTP/MCP、假时钟与本地文件装配。"""

from dataclasses import replace
from datetime import timedelta

from tests.agents.tooling.tool_support import Clock, initial_events
from tests.server.director.referee_support import harness
from tests.server.http.player_support import UtcClock

from pkddz.agents.mcp.mcp_access import PlayerAccess, PlayerAccessConfig
from pkddz.agents.mcp_server import McpServer
from pkddz.engine import Seat
from pkddz.server import AppExtensions, RuntimeRegistry, create_app
from pkddz.server.http.player_api import create_player_router
from pkddz.store import GameRecord, append_events, create_game
from pkddz.tournament import open_track_database


def utc():
    return "2026-11-29T00:00:00Z"


def seed(database, game_id="game", events=None):
    if events is None:
        events = initial_events()
    connection = database.connection
    create_game(
        connection,
        GameRecord(
            id=game_id,
            track_id="track",
            deal_id="deal",
            perm_idx=0,
            seat_map={"0": "agent0", "1": "agent1", "2": "agent2"},
        ),
    )
    records = [item.model_dump(mode="json") for item in events]
    for record in records:
        record["game_id"] = game_id
    append_events(connection, game_id, records)


class RuntimeHarness:
    """本机真实 App/PlayerAccess/McpServer 共用同一 BoundDatabase 与 registry。"""

    def __init__(self, tmp_path, *, events=None, extra_game=False):
        """以已有库工厂附着；默认16查询/2提交，凭证仅为本机合成值。"""
        tmp_path.mkdir(parents=True, exist_ok=True)
        template = harness(tmp_path)
        self.path = tmp_path / "runtime.sqlite"
        with open_track_database(self.path) as database:
            seed(database, events=events)
            if extra_game:
                seed(database, "other")
        self.clock = Clock()
        self.registry = RuntimeRegistry.open(self.path, self.clock, utc)
        self.config = replace(
            template.config,
            referee=replace(
                template.config.referee,
                database=self.path,
                control=self.control,
            ),
        )
        self.wall = UtcClock()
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

    async def control(self, game_id, action):
        """T24 control 只委托本卡 B1 的空闲/外部回合控制。"""
        if action == "suspend":
            return await self.registry.suspend_manual(game_id)
        return await self.registry.resume_manual(game_id)

    def auth(self, seat=0):
        """返回本地合成玩家 bearer。"""
        return {"Authorization": f"Bearer {self.tokens[seat]}"}

    async def close(self):
        """排空全部已提交通知后释放 registry 的整库租约和连接。"""
        await self.registry.close()
