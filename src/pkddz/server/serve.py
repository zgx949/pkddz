"""显式 opt-in 服务装配：同 loop、已有库、唯一 hub、只选本地 TTS。"""

import argparse
import asyncio
import logging
import math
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
from pydantic import JsonValue
from starlette.types import Receive, Scope, Send

from pkddz.agents import BaseAgent, DriverPolicy, PlayerBoundary, mcp_server
from pkddz.engine import (
    GameBoundaryError,
    GameState,
    GameStatus,
    MillisecondClock,
    Seat,
)
from pkddz.server.app import AppExtensions, ServerConfig, create_app
from pkddz.server.arena.arena_session import ArenaSession
from pkddz.server.arena.arena_show import TimelineSpeech
from pkddz.server.bootstrap.serve_args import arguments as _arguments
from pkddz.server.bootstrap.serve_args import token as _token
from pkddz.server.bootstrap.serve_config import (
    ServeManifest,
    load_manifest,
    validate_resources,
)
from pkddz.server.bootstrap.serve_lifespan import (
    ServeLifespan,
    ServeShutdownError,
    ServeShutdownGate,
    ServeUvicornServer,
)
from pkddz.server.bootstrap.serve_player import schema as _schema
from pkddz.server.bootstrap.serve_player import security as _security
from pkddz.server.bootstrap.serve_static import create_static_router
from pkddz.server.director.referee_models import (
    LocalResources,
    RefereeAuth,
    RefereeError,
    RefereeResources,
    RefereeSnapshot,
    Track,
)
from pkddz.server.http.player_api import create_player_router
from pkddz.server.media_registry import MediaRegistry
from pkddz.server.roles.seat_roles_service import apply_snapshot
from pkddz.server.runtime.runtime_control import RuntimeController, StopWait
from pkddz.server.runtime.runtime_driver import AgentFactory
from pkddz.server.runtime.runtime_registry import GameRuntime, RuntimeRegistry
from pkddz.server.show_source import ShowTimelineSource
from pkddz.server.showmatch.live.showmatch_assembly import (
    RuntimeDependencies,
    ShowmatchAssembly,
    close_hooks,
    open_runtime,
)
from pkddz.show import SeatPresentation
from pkddz.tournament import BoundDatabase
from pkddz.tts import TTSProvider, VolcengineSeed3Provider

_LOGGER = logging.getLogger(__name__)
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
        self.showmatch: ShowmatchAssembly | None = None
        self.mcp: mcp_server.McpServer | None = None
        self.lifecycle: ServeLifespan | None = None
        self.inner: FastAPI | None = None
        self._start_lock = asyncio.Lock()
        self._owned_tts: VolcengineSeed3Provider | None = None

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
        open_runtime(
            self,
            RuntimeDependencies(
                self.dependencies.agent_factory,
                self.dependencies.policy,
                self.dependencies.clock,
                self.dependencies.wait_stop,
            ),
            _wait,
        )

    def _runtime_utc(self) -> str:
        return self.dependencies.utc().isoformat()

    def _require_runtime(self) -> tuple[RuntimeRegistry, RuntimeController]:
        if self.registry is None or self.controller is None:
            raise ServeShutdownError("Serve runtime unavailable")
        return self.registry, self.controller

    def _application(self) -> FastAPI:
        registry, controller = self._require_runtime()
        media = MediaRegistry(self.manifest.audio_dir, self.manifest.audio_hashes)
        speech = self._speech()
        source = ShowTimelineSource(
            self.manifest.database,
            self._base_presentations,
            speech.select,
            media,
        )
        self.mcp = self._player_access(registry)
        self.lifecycle = ServeLifespan(
            self.app,
            self.mcp,
            controller,
            self.manifest.shutdown_drain_timeout_s,
            close_hooks(self.showmatch, self._arena_close),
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
        if self.showmatch is not None:
            self.showmatch.attach(
                app,
                self.auth,
                speech.manifest,
                media,
                speech.arena,
                self.manifest.voice_map(),
            )
        return app

    def _player_access(self, registry: RuntimeRegistry) -> mcp_server.McpServer:
        access = mcp_server.PlayerAccess(
            mcp_server.PlayerAccessConfig(
                registry.database.connection,
                registry.session,
                self.dependencies.utc,
                (self.auth.token,),
            )
        )
        return mcp_server.McpServer(access, schema=_schema, security=_security())

    def _speech(self) -> TimelineSpeech:
        speech = self.manifest.speech(self.dependencies.tts)
        if self.dependencies.tts is None and isinstance(
            speech.manifest, VolcengineSeed3Provider
        ):
            self._owned_tts = speech.manifest
        return speech

    def _config(self, source: ShowTimelineSource, media: MediaRegistry) -> ServerConfig:
        _, controller = self._require_runtime()
        manifest = self.manifest
        resources = RefereeResources(
            manifest.database,
            tuple(Track(track.id, track.name) for track in manifest.tracks),
            self.snapshot,
            controller.control,
            source,
            agent_journals=self._agent_journals(),
        )
        local = LocalResources(
            manifest.overrides_dir,
            manifest.audio_dir,
            frozenset(manifest.audio_hashes),
            media_registry=media,
        )
        return ServerConfig(self.auth, resources, local)

    def _agent_journals(self) -> Path | None:
        """监控只接收可信 opt-in sidecar 目录，没有运行时写者能力。"""
        config = self.manifest.showmatch
        if config is not None and config.enabled:
            return config.journal_dir
        return None

    def _base_presentations(self, state: GameState) -> Sequence[SeatPresentation]:
        """从可信清单或持久动态席位事实选择展示字段，不读取模型秘密。"""
        if self.showmatch is not None:
            seats = self.showmatch.presentations(state)
            if seats is not None:
                return seats
        seats = self.manifest.seats.for_game(
            state.created.game_id, state.created.payload.seat_map
        )
        voices = self.manifest.voice_map()
        if voices is not None:
            return tuple(
                item.model_copy(update={"voice": voices[int(item.seat)]})
                for item in seats
            )
        return seats

    def presentations(self, state: GameState) -> Sequence[SeatPresentation]:
        """Use the same persisted roles for director metadata and spectator sources."""
        return apply_snapshot(
            self.manifest.database, state, self._base_presentations(state)
        )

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
        if self.showmatch is not None:
            await self.showmatch.quiesce()
        if self.controller is not None:
            await self.controller.close()
        elif self.registry is not None:
            await self.registry.close()
        elif self.database is not None:
            self.database.close()
        await self._arena_close()

    async def _arena_close(self) -> None:
        if self.showmatch is not None:
            await self.showmatch.aclose()
        if self.arena is not None:
            await self.arena.aclose()
        if self._owned_tts is not None:
            await self._owned_tts.aclose()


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
