"""server 层唯一showmatch装配；借同Arena账本/准入/原controller。"""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Protocol

from fastapi import FastAPI

from pkddz.agents import BaseAgent, DriverPolicy, PlayerBoundary, RetryPolicy
from pkddz.engine import GameState, MillisecondClock, Seat
from pkddz.server.arena.arena_api import create_arena_router
from pkddz.server.arena.arena_session import ArenaSession
from pkddz.server.audit.arena_audit_api import create_audit_router
from pkddz.server.bootstrap.serve_config import ServeManifest
from pkddz.server.bootstrap.serve_hooks import CloseHooks
from pkddz.server.director.referee_models import (
    RefereeAuth,
    RefereeResources,
    RefereeSnapshot,
)
from pkddz.server.media_registry import MediaRegistry
from pkddz.server.providers.arena_settings_api import create_provider_router
from pkddz.server.runtime.runtime_control import RuntimeController, StopWait
from pkddz.server.runtime.runtime_driver import AgentFactory
from pkddz.server.runtime.runtime_registry import GameRuntime, RuntimeRegistry
from pkddz.server.showmatch.live.showmatch_api import create_showmatch_router
from pkddz.server.showmatch.live.showmatch_runtime import ShowmatchClock
from pkddz.server.showmatch.live.showmatch_session import (
    ShowmatchResources,
    ShowmatchSession,
)
from pkddz.server.showmatch.showmatch_config import ShowmatchConfig
from pkddz.server.showmatch.showmatch_history import (
    presentations,
    read_facts,
    reconcile,
)
from pkddz.server.showmatch.showmatch_source import (
    ShowmatchReadResources,
    ShowmatchSource,
)
from pkddz.show import SeatPresentation
from pkddz.tournament import BoundDatabase, open_existing_track_database
from pkddz.tts import TTSProvider


@dataclass(frozen=True)
class ShowmatchLimits:
    """同服务可信端口与停止时限。"""

    timeout: float
    port: int


class ShowmatchAssembly:
    """无opt-in时只透传旧agent工厂/关闭回调，默认API与状态语义不变。"""

    def __init__(
        self,
        arena: ArenaSession,
        config: ShowmatchConfig | None,
        clock: ShowmatchClock,
        policy: DriverPolicy,
        limits: ShowmatchLimits,
    ) -> None:
        """不创建第二ledger、controller或服务准入锁。"""
        self.arena, self.config, self.clock = arena, config, clock
        self.policy, self.timeout, self.port = policy, limits.timeout, limits.port
        self.session: ShowmatchSession | None = None
        self.source: ShowmatchSource | None = None
        self.seat_voices: Mapping[int, str] | None = None

    def bind(self, controller: RuntimeController) -> None:
        """唯一controller创建后绑定；历史检查只封锁，不恢复owner。"""
        self.arena.bind(controller)
        config = self.config
        if config is not None and config.enabled:
            self.arena.admission.strict_errors = True
            resources = ShowmatchResources(
                self.arena, config, controller, self.clock, self.policy, self.timeout
            )
            self.session = ShowmatchSession(resources)
        self.arena.admission.before_spending = partial(
            reconcile, self.arena.ledger, self.arena.registry.database.path, config
        )
        self.arena.admission.check_spending()

    def agent(
        self, runtime: GameRuntime, seat: Seat, boundary: PlayerBoundary
    ) -> BaseAgent | None:
        """Showmatch先按可信journal分派，其余仍委托旧Arena/fallback。"""
        if self.session is not None:
            agent = self.session.providers.play_agent(runtime, seat, boundary)
            if agent is not None:
                return agent
        return self.arena.agent(runtime, seat, boundary)

    def attach(  # noqa: PLR0913, PLR0917 -- shared resources and physical voice map
        self,
        app: FastAPI,
        auth: RefereeAuth,
        provider: TTSProvider,
        media: MediaRegistry,
        arena_tts: TTSProvider | None,
        seat_voices: Mapping[int, str] | None = None,
    ) -> None:
        """旧Arena接线等价抽取；只有opt-in挂新路由。"""
        self.seat_voices = seat_voices
        self.arena.attach(media, arena_tts, auth.token, seat_voices)
        app.include_router(create_arena_router(self.arena, self.port))
        app.include_router(create_provider_router(self.arena, self.port))
        self._audit_routes(app, auth)
        session = self.session
        if session is None:
            return
        self.source = ShowmatchSource(
            ShowmatchReadResources(
                self.arena.registry.database.path,
                session.config,
                self.arena.ledger,
                session.metadata,
                provider,
                media,
                seat_voices,
                tuple(self.arena.configured_players),
            )
        )
        app.include_router(
            create_showmatch_router(session, self.source, self.port, auth)
        )

    def _audit_routes(self, app: FastAPI, auth: RefereeAuth) -> None:
        directory = None
        if self.config is not None and self.config.enabled:
            directory = self.config.journal_dir
        resources = RefereeResources(
            self.arena.registry.database.path,
            (),
            lambda _state: RefereeSnapshot(None, {}),
            agent_journals=directory,
        )
        app.include_router(
            create_audit_router(
                resources, auth, self.port, self.arena.provider_settings.secrets
            )
        )

    def presentations(self, state: GameState) -> Sequence[SeatPresentation] | None:
        """仅新方言取可信journal动态元数据，不改变事项73或旧Arena。"""
        if self.config is None or not state.created.game_id.startswith("showmatch-"):
            return None
        facts = read_facts(
            self.arena.registry.database.path, self.config, state.created.game_id
        )
        if facts.game is None:
            raise ValueError("缺少canonical动态席位")
        return presentations(self.config, facts.game, self.seat_voices)

    def close_hooks(
        self, after: Callable[[], Awaitable[None]]
    ) -> CloseHooks | Callable[[], Awaitable[None]]:
        """默认仍是原Callable，opt-in才加DB前持续写者排干。"""
        if self.session is None:
            return after
        return CloseHooks(self.session.quiesce, after)

    async def quiesce(self) -> None:
        """启动部分失败也在DB关闭前保留和排干新写者。"""
        if self.session is not None:
            await self.session.quiesce()

    async def aclose(self) -> None:
        """仅关闭新session拥有的SDK/sidecar，Arena随后最终关ledger。"""
        if self.session is not None:
            await self.session.aclose()


def close_hooks(
    assembly: ShowmatchAssembly | None, after: Callable[[], Awaitable[None]]
) -> CloseHooks | Callable[[], Awaitable[None]]:
    """保持旧Callable第五槽，新增opt-in资源时才包装前后钩子。"""
    if assembly is None:
        return after
    return assembly.close_hooks(after)


@dataclass(frozen=True)
class RuntimeDependencies:
    """原serve运行时依赖的窄值，不导入其父模块。"""

    factory: AgentFactory
    policy: DriverPolicy | None
    clock: MillisecondClock
    stop: StopWait | None


class RuntimeOwner(Protocol):
    """等价装配期间即时登记归属，启动失败仍由原Bundle关闭已取得资源。"""

    manifest: ServeManifest
    database: BoundDatabase | None
    registry: RuntimeRegistry | None
    arena: ArenaSession | None
    controller: RuntimeController | None
    showmatch: ShowmatchAssembly | None

    def _runtime_utc(self) -> str: ...


def open_runtime(
    owner: RuntimeOwner,
    dependencies: RuntimeDependencies,
    wait: Callable[[int], Awaitable[None]],
) -> None:
    """原serve顺序不变；每步先登记到原owner，失败不丢连接/ledger归属。"""
    owner.database = open_existing_track_database(owner.manifest.database)
    owner.registry = RuntimeRegistry(
        owner.database, dependencies.clock, owner._runtime_utc
    )
    policy, factory = dependencies.policy, dependencies.factory
    config = owner.manifest.arena
    if config is not None and config.enabled:
        owner.arena = ArenaSession(
            config, owner.registry, owner._runtime_utc, owner.manifest.overrides_dir
        )
        owner.arena.fallback = factory
        factory = owner.arena.agent
        policy = DriverPolicy(RetryPolicy(3, 400, 1200, respect_deadline=True), wait)
    if policy is None:
        policy = DriverPolicy(RetryPolicy(), wait)
    if owner.arena is not None:
        owner.showmatch = ShowmatchAssembly(
            owner.arena,
            owner.manifest.showmatch,
            ShowmatchClock(dependencies.clock, owner._runtime_utc),
            policy,
            ShowmatchLimits(owner.manifest.stop_timeout_s, owner.manifest.port),
        )
        factory = owner.showmatch.agent
    owner.controller = RuntimeController(
        owner.registry,
        factory,
        policy,
        stop_timeout_s=owner.manifest.stop_timeout_s,
        wait_stop=dependencies.stop,
    )
    if owner.showmatch is not None:
        owner.showmatch.bind(owner.controller)
