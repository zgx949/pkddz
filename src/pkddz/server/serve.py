"""显式 opt-in 服务装配：同 loop、已有库、唯一 hub、只选本地 TTS。"""

import argparse
import asyncio
import logging
import math
import os
import sqlite3
import time
import wave
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import typer
import uvicorn
import yaml
from fastapi import FastAPI
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import JsonValue, TypeAdapter
from starlette.types import Receive, Scope, Send

from pkddz.agents import (
    BaseAgent,
    DriverPolicy,
    PlayerBoundary,
    RetryPolicy,
    ToolDefinition,
    export_mcp_tools,
    mcp_server,
)
from pkddz.engine import (
    GameBoundaryError,
    GameState,
    GameStatus,
    MillisecondClock,
    Seat,
)
from pkddz.server.app import AppExtensions, ServerConfig, create_app
from pkddz.server.arena_api import create_arena_router
from pkddz.server.arena_session import ArenaSession
from pkddz.server.media_registry import MediaRegistry
from pkddz.server.player_api import create_player_router
from pkddz.server.referee_models import (
    LocalResources,
    RefereeAuth,
    RefereeError,
    RefereeResources,
    RefereeSnapshot,
    Track,
)
from pkddz.server.runtime_control import RuntimeController, StopWait
from pkddz.server.runtime_driver import AgentFactory
from pkddz.server.runtime_registry import GameRuntime, RuntimeRegistry
from pkddz.server.serve_config import ServeManifest, load_manifest, validate_resources
from pkddz.server.serve_lifespan import (
    ServeLifespan,
    ServeShutdownError,
    ServeShutdownGate,
    ServeUvicornServer,
)
from pkddz.server.serve_static import create_static_router
from pkddz.server.show_source import ShowTimelineSource
from pkddz.show import SeatPresentation
from pkddz.store import JsonObject
from pkddz.tournament import BoundDatabase, open_existing_track_database
from pkddz.tts import TTSProvider

_LOGGER = logging.getLogger(__name__)
_JSON_OBJECT = TypeAdapter(JsonObject)
_MILLISECONDS = 1000


def _clock() -> int:
    return time.monotonic_ns() // 1_000_000


def _utc() -> datetime:
    return datetime.now(UTC)


def _external_seat(
    runtime: GameRuntime, seat: Seat, boundary: PlayerBoundary
) -> BaseAgent | None:
    del runtime, seat, boundary
    return None


async def _wait(milliseconds: int) -> None:
    await asyncio.sleep(milliseconds / _MILLISECONDS)


@dataclass(frozen=True)
class ServeDependencies:
    """显式可信测试/进程内依赖；默认无模型工厂，不读取模型配置或 key。"""

    agent_factory: AgentFactory = _external_seat
    policy: DriverPolicy | None = None
    clock: MillisecondClock = _clock
    utc: Callable[[], datetime] = _utc
    tts: TTSProvider | None = None
    wait_stop: StopWait | None = None


class ServeBundle:
    """拥有服务实例资源；ASGI startup 内装配，使失败/取消能 await 精确收尾。"""

    def __init__(
        self,
        manifest: ServeManifest,
        auth: RefereeAuth,
        dependencies: ServeDependencies,
    ) -> None:
        """先保存可信输入，网络与数据库资源只在当前 loop 的 start 中取得。"""
        self.manifest = manifest
        self.auth = auth
        self.dependencies = dependencies
        self.app = ServeShutdownGate(self)
        self.database: BoundDatabase | None = None
        self.registry: RuntimeRegistry | None = None
        self.controller: RuntimeController | None = None
        self.arena: ArenaSession | None = None
        self.mcp: mcp_server.McpServer | None = None
        self.lifecycle: ServeLifespan | None = None
        self.inner: FastAPI | None = None
        self._start_lock = asyncio.Lock()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """外层门已计数；lifespan 前装配一次并透传给正式 app。"""
        if self.inner is None:
            if scope["type"] != "lifespan":
                raise ServeShutdownError("Serve startup required")
            await self.start()
        if self.inner is None:
            raise ServeShutdownError("Serve startup failed")
        await self.inner(scope, receive, send)

    async def start(self) -> None:
        """同 loop 创建连接→registry/lease→controller→正式 app；失败立即收尾。"""
        async with self._start_lock:
            if self.inner is not None:
                return
            ready = False
            try:
                validate_resources(self.manifest)
                self._open_runtime()
                self.inner = self._application()
                ready = True
            finally:
                if not ready:
                    await self.close()

    def _open_runtime(self) -> None:
        self.database = open_existing_track_database(self.manifest.database)
        self.registry = RuntimeRegistry(
            self.database, self.dependencies.clock, self._runtime_utc
        )
        policy = self.dependencies.policy
        factory = self.dependencies.agent_factory
        arena = self.manifest.arena
        if arena is not None and arena.enabled:
            self.arena = ArenaSession(
                arena, self.registry, self._runtime_utc, self.manifest.overrides_dir
            )
            self.arena.fallback = factory
            factory = self.arena.agent
            policy = DriverPolicy(RetryPolicy(max_attempts=1), _wait)
        if policy is None:
            policy = DriverPolicy(RetryPolicy(), _wait)
        self.controller = RuntimeController(
            self.registry,
            factory,
            policy,
            stop_timeout_s=self.manifest.stop_timeout_s,
            wait_stop=self.dependencies.wait_stop,
        )
        if self.arena is not None:
            self.arena.bind(self.controller)

    def _runtime_utc(self) -> str:
        return self.dependencies.utc().isoformat()

    def _require_runtime(self) -> tuple[RuntimeRegistry, RuntimeController]:
        if self.registry is None or self.controller is None:
            raise ServeShutdownError("Serve runtime unavailable")
        return self.registry, self.controller

    def _application(self) -> FastAPI:
        registry, controller = self._require_runtime()
        media = MediaRegistry(self.manifest.audio_dir, self.manifest.audio_hashes)
        provider = self.dependencies.tts
        if provider is None:
            provider = self.manifest.provider()
        source = ShowTimelineSource(
            self.manifest.database, self.presentations, provider, media
        )
        access = mcp_server.PlayerAccess(
            mcp_server.PlayerAccessConfig(
                registry.database.connection,
                registry.session,
                self.dependencies.utc,
                (self.auth.token,),
            )
        )
        self.mcp = mcp_server.McpServer(access, schema=_schema, security=_security())
        self.lifecycle = ServeLifespan(
            self.app,
            self.mcp,
            controller,
            self.manifest.shutdown_drain_timeout_s,
            self._arena_close,
        )
        app = create_app(
            self._config(source, media),
            AppExtensions(
                create_player_router(self.mcp),
                self.mcp,
                self.lifecycle.lifespan,
                registry.bind_hub,
            ),
        )
        app.include_router(create_static_router(self.manifest.web_dist))
        if self.arena is not None:
            self.arena.attach(media, self.dependencies.tts, self.auth.token)
            app.include_router(create_arena_router(self.arena, self.manifest.port))
        return app

    def _config(self, source: ShowTimelineSource, media: MediaRegistry) -> ServerConfig:
        _, controller = self._require_runtime()
        manifest = self.manifest
        resources = RefereeResources(
            manifest.database,
            tuple(Track(track.id, track.name) for track in manifest.tracks),
            self.snapshot,
            controller.control,
            source,
        )
        local = LocalResources(
            manifest.overrides_dir,
            manifest.audio_dir,
            frozenset(manifest.audio_hashes),
            media_registry=media,
        )
        return ServerConfig(self.auth, resources, local)

    def presentations(self, state: GameState) -> Sequence[SeatPresentation]:
        """只从可信清单选择完整展示字段，不读取玩家/模型秘密。"""
        return self.manifest.seats.for_game(state.created.game_id)

    def snapshot(self, state: GameState) -> RefereeSnapshot:
        """只查公开 active_budget；历史只读不会创建运行时或消耗预算。"""
        registry, _ = self._require_runtime()
        agents: dict[str, JsonValue] = {
            item.agent_id: item.model_dump(mode="json")
            for item in self.presentations(state)
        }
        budget = registry.active_budget(state.created.game_id)
        return RefereeSnapshot(budget, agents, allow_unknown_budget=budget is None)

    async def start_games(self) -> None:
        """只由显式开关调用；先验证所有指定局均 DEALT，再开首回合。"""
        registry, _ = self._require_runtime()
        games = tuple(
            registry.game(game_id) for game_id in self.manifest.start_dealt_games
        )
        if any(game.engine.state.status != GameStatus.DEALT for game in games):
            raise GameBoundaryError("Explicit start requires DEALT games")
        for game in games:
            await game.start()

    async def close(self) -> None:
        """保留失败关闭的资源归属；注入 Provider 始终由调用方拥有。"""
        if self.lifecycle is not None:
            await self.lifecycle.close()
            return
        if self.controller is not None:
            await self.controller.close()
        elif self.registry is not None:
            await self.registry.close()
        elif self.database is not None:
            self.database.close()
        await self._arena_close()

    async def _arena_close(self) -> None:
        if self.arena is not None:
            await self.arena.aclose()


def _schema(definition: ToolDefinition) -> JsonObject:
    schemas = {str(tool["name"]): tool["inputSchema"] for tool in export_mcp_tools()}
    return _JSON_OBJECT.validate_python(schemas[definition.name])


def _security() -> TransportSecuritySettings:
    return TransportSecuritySettings(
        allowed_hosts=[
            "127.0.0.1:*",
            "localhost:*",
            "[::1]:*",
            "127.0.0.1",
            "localhost",
            "[::1]",
        ],
        allowed_origins=["http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*"],
    )


def create_serve_app(
    manifest: ServeManifest,
    referee_token: str,
    *,
    dependencies: ServeDependencies | None = None,
) -> ServeBundle:
    """返回同 loop 服务所有者；ASGI startup 取得资源，失败由异步收尾释放。"""
    asyncio.get_running_loop()
    validate_resources(manifest)
    auth = RefereeAuth(referee_token)
    if dependencies is None:
        dependencies = ServeDependencies()
    return ServeBundle(manifest, auth, dependencies)


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="显式本机服务")
    parser.add_argument("manifest", type=Path)
    tokens = parser.add_mutually_exclusive_group(required=True)
    tokens.add_argument("--referee-token-file", type=Path)
    tokens.add_argument("--referee-token-env")
    parser.add_argument("--port", type=int)
    parser.add_argument("--start-games", action="store_true")
    return parser.parse_args()


def _token(arguments: argparse.Namespace) -> str:
    if arguments.referee_token_file is not None:
        value = arguments.referee_token_file.read_text(encoding="utf-8").strip()
    else:
        value = os.environ.get(arguments.referee_token_env, "").strip()
    return RefereeAuth(value).token


async def _run(arguments: argparse.Namespace) -> int:
    manifest = load_manifest(arguments.manifest)
    if arguments.port is not None:
        manifest = ServeManifest.model_validate(
            {**manifest.model_dump(), "port": arguments.port}
        )
    bundle = create_serve_app(manifest, _token(arguments))
    try:
        await bundle.start()
        if arguments.start_games:
            await bundle.start_games()
        config = uvicorn.Config(
            bundle.app,
            host=manifest.host,
            port=manifest.port,
            loop="asyncio",
            workers=1,
            proxy_headers=False,
            forwarded_allow_ips="",
            timeout_graceful_shutdown=math.ceil(manifest.shutdown_drain_timeout_s),
            access_log=False,
        )
        server = ServeUvicornServer(
            config, bundle.app, manifest.shutdown_drain_timeout_s
        )
        await server.serve()
        if not server.started or bundle.app.drain_failed:
            return 1
        return 0
    finally:
        await bundle.close()


def main() -> None:
    """纯静态失败文本；不把凭证、清单、磁盘路径或异常输入打印到日志。"""
    arguments = _arguments()
    code = 1
    try:
        code = asyncio.run(_run(arguments))
    except (
        ValueError,
        OSError,
        sqlite3.Error,
        yaml.YAMLError,
        wave.Error,
        RefereeError,
        ServeShutdownError,
    ):
        typer.echo("服务启动或关闭失败：请检查显式配置与运行状态。", err=True)
    raise SystemExit(code)


if __name__ == "__main__":
    main()
