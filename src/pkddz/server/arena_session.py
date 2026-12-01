"""Arena 建局与直播装配；复用唯一 registry/controller，不实现第二比赛引擎。"""

import asyncio
from collections.abc import Callable, Mapping
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import Literal, cast
from uuid import uuid4

from pydantic import TypeAdapter

from pkddz.agents import BaseAgent, PlayerBoundary
from pkddz.engine import (
    GameBoundaryError,
    GameState,
    GameStatus,
    Seat,
    build_referee_view,
)
from pkddz.server.arena_admission import SessionAdmission
from pkddz.server.arena_budget import money_text
from pkddz.server.arena_config import (
    DEFAULT_PLAYERS,
    ArenaConfig,
    CachedSpeech,
    Players,
    _CachedTimeline,
    _Game,
    _ObservedAgent,
    provider_factory,
    read_credential,
)
from pkddz.server.arena_cost import ArenaBudgetExhaustedError, ArenaLedger
from pkddz.server.arena_dealing import _InitializingGame, launch_dealt_game
from pkddz.server.arena_facts import ArenaFacts, create_arena_facts
from pkddz.server.arena_show import (
    ArenaPresentations,
    arena_drama,
    persist_arena_roles,
)
from pkddz.server.arena_status import game_status
from pkddz.server.media_registry import MediaRegistry
from pkddz.server.referee_backups import BackupAuthority
from pkddz.server.referee_models import RefereeError
from pkddz.server.referee_timeline import RefereeTimeline
from pkddz.server.roster_admission import (
    _SpendingUnavailableError,
    configured_players,
    require_roster,
)
from pkddz.server.runtime_control import RuntimeController
from pkddz.server.runtime_driver import AgentFactory
from pkddz.server.runtime_registry import GameRuntime, RuntimeRegistry
from pkddz.server.seat_roles import Roles
from pkddz.server.seat_roles_service import public_labels
from pkddz.server.seat_roles_store import read_snapshot
from pkddz.server.show_source import ShowTimelineSource
from pkddz.store import JsonObject
from pkddz.tts import MacOSSayProvider, TTSProvider

_JSON = TypeAdapter(JsonObject)
_TERMINAL = (GameStatus.FINISHED, GameStatus.FORFEITED)


class ArenaSession(ArenaPresentations):
    """同一服务的 Arena owner；外部门排干且 controller 关闭后释放自有资源。"""

    def __init__(
        self,
        config: ArenaConfig,
        registry: RuntimeRegistry,
        utc: Callable[[], str],
        overrides: Path,
        *,
        admission: SessionAdmission | None = None,
    ) -> None:
        """显式启动才打开账本及指定凭据；失败立即释放已取得的锁。"""
        self.registry = registry
        self.utc = utc
        self.overrides = overrides
        self.controller: RuntimeController | None = None
        self.fallback: AgentFactory | None = None
        self.timeline: RefereeTimeline | None = None
        self.games: dict[str, _Game] = {}
        self.current: str | None = None
        if admission is None:
            admission = SessionAdmission()
        self.admission = admission
        self.lock = admission.lock
        self.closing = False
        self.ledger = ArenaLedger(config)
        try:
            key = read_credential(config)
            self.configured = key is not None
            factory = provider_factory()
            self.providers = factory(config, self.ledger, utc, key)
            self.configured_players = configured_players(
                self.providers, deepseek=self.configured
            )
        except BaseException:
            self.ledger.close()
            raise

    @property
    def config(self) -> ArenaConfig:
        """运行中读取共享账本的最新预算配置。"""
        return self.ledger.config

    def bind(self, controller: RuntimeController) -> None:
        """只绑定本服务唯一 controller，重复同对象幂等。"""
        if self.controller is not None and self.controller is not controller:
            raise ValueError("Arena controller ownership conflict")
        self.controller = controller

    def attach(
        self,
        media: MediaRegistry,
        tts: TTSProvider | None,
        token: str,
        seat_voices: Mapping[int, str] | None = None,
    ) -> None:
        """同媒体能力库登记本地新语音；原 wav_import 映射不改动。"""
        if tts is None:
            tts = MacOSSayProvider(media.audio_dir)
        if not isinstance(tts, CachedSpeech):
            tts = CachedSpeech(tts)
        self.seat_voices = seat_voices
        source = ShowTimelineSource(
            self.registry.database.path,
            self._base_presentations,
            tts,
            media,
            best_effort_tts=True,
        )
        self.timeline = RefereeTimeline(
            _CachedTimeline(source, self.registry),
            self.overrides,
            authority=BackupAuthority(token),
        )

    def agent(
        self, runtime: GameRuntime, seat: Seat, boundary: PlayerBoundary
    ) -> BaseAgent | None:
        """仅供原 RuntimeController 的固定同席工厂。"""
        if runtime.engine.game_id in self.games:
            observe = partial(self._observe, runtime.engine.game_id)
            observe()
            return _ObservedAgent(
                self.providers.agent(runtime, seat, boundary), observe
            )
        if self.fallback is not None:
            return self.fallback(runtime, seat, boundary)
        return None

    def _controller(self) -> RuntimeController:
        if self.closing or self.controller is None:
            raise RefereeError(503, "Arena unavailable")
        return self.controller

    async def create(
        self, players: Players, seed: int, cap: Decimal, *, roles: Roles | None = None
    ) -> JsonObject:
        """串行准入，一次只活跃一局；完整首事实与费用身份落盘后才 launch。"""
        async with self.lock:
            controller = self._controller()
            self.admission.require_idle()
            require_roster(
                players, self.configured_players, limited=self.ledger.limit_enabled
            )
            if "deepseek" in players and not self.configured:
                raise RefereeError(503, "DeepSeek unavailable")
            if "deepseek" in players and self.ledger.limit_enabled:
                self.admission.check_spending()
            if "deepseek" in players and self.ledger.spending_blocked:
                raise _SpendingUnavailableError(503, "Arena spending unavailable")
            game_id = "arena-" + uuid4().hex
            persist_arena_roles(self, game_id, players, roles)
            self.admission.claim(game_id, partial(self._status, game_id))
            self.ledger.create(game_id, cap)
            self.providers.configure(game_id, players)
            create_arena_facts(
                ArenaFacts(self.registry, game_id, players, seed, self.utc)
            )
            task = await launch_dealt_game(self, game_id, players, controller)
            self.games[game_id] = _Game(players, task)
            self.current = game_id
            task.add_done_callback(partial(self._settled, game_id))
            # 201 前等原 controller 真正开始；请求取消不取消所拥有的驱动 Task。
            await self.games[game_id].wait_startup(self.games[game_id].started.wait())
            if self.registry.game(game_id).engine.state.status == GameStatus.DEALT:
                raise RefereeError(503, "Arena startup unavailable")
            return self.status()

    def _settled(self, game_id: str, task: asyncio.Task[GameState]) -> None:
        game = self.games[game_id]
        if task is not game.task:
            return
        game.started.set()
        state = self.registry.game(game_id).engine.state
        failed = not task.cancelled() and task.exception() is not None
        exhausted = self.controller is not None and (
            self.controller.provider_exhausted(game_id)
        )
        if not self.ledger.spending_blocked and (
            exhausted
            or (failed and isinstance(task.exception(), ArenaBudgetExhaustedError))
        ):
            game.stopped = True
            game.error = "请求失败或预算不足；费用已保守核销，可调预算并开始新局"
        elif failed or state.status not in (*_TERMINAL, GameStatus.SUSPENDED):
            game.error = "Arena execution paused; explicit control required"
        if (
            state.status == GameStatus.DEALT
            and self.current == game_id
            and not self.admission.strict_errors
        ):
            self.current = None
            self.admission.release(game_id)

    def _observe(self, game_id: str) -> None:
        game = self.games[game_id]
        task = cast("asyncio.Task[GameState] | None", asyncio.current_task())
        if task is None:
            raise RuntimeError("Arena driver task required")
        self._track(game_id, task)
        state = self.registry.game(game_id).engine.state
        if state.turn is not None:
            game.turn_id = state.turn.payload.turn_id
        game.started.set()

    def _track(self, game_id: str, task: asyncio.Task[GameState]) -> None:
        game = self.games[game_id]
        if task is not game.task:
            game.task = task
            task.add_done_callback(partial(self._settled, game_id))
        if task.done():
            self._settled(game_id, task)

    def _game(self, game_id: str) -> _Game:
        self._controller()
        game = self.games.get(game_id)
        if game is None or isinstance(game, _InitializingGame):
            raise RefereeError(404, "Arena game missing")
        return game

    def _status(self, game_id: str) -> str:
        game = self.games[game_id]
        state = self.registry.game(game_id).engine.state
        return game_status(state, game)

    def status(self, game_id: str | None = None) -> JsonObject:
        """诚实报告真实模型调用与共享费用；未知支出返回 null。"""
        self._controller()
        if game_id is None:
            game_id = self.current
        cost: Decimal | None = Decimal(0)
        calls, cap = 0, self.config.game_cap_usd
        players, status, error = DEFAULT_PLAYERS, "idle", None
        if game_id is not None:
            game = self._game(game_id)
            if game.task.done():
                self._settled(game_id, game.task)
            calls, cost, _reserved, cap = self.ledger.game(game_id)
            players, status, error = game.players, self._status(game_id), game.error
            if cost is None:
                error = "Arena spending paused; trusted reconciliation required"
        if self.ledger.has_unpriced:
            error = "存在未定价网关历史，费用未知；预算开启时付费选手封锁"
        return {
            "enabled": True,
            "deepseek_configured": self.configured,
            "configured_players": list(self.configured_players),
            "model_id": self.config.model_id,
            "active_game_id": game_id,
            "status": status,
            "players": list(players),
            "calls": calls,
            "cost_usd": money_text(cost),
            "reserved_usd": str(self.ledger.reserved),
            "game_cap_usd": str(cap),
            "total_cap_usd": str(self.config.total_cap_usd),
            "spent_usd": money_text(self.ledger.spent),
            "spending_blocked": self.ledger.spending_blocked,
            "budget_limit_enabled": self.ledger.limit_enabled,
            "error": error,
        }

    async def reconcile_conservative(self) -> JsonObject:
        """共享准入锁内排除运行、暂停和在途驱动，再保守核销全部预留。"""
        async with self.lock:
            self._controller()
            self.admission.require_idle()
            if any(not game.task.done() for game in self.games.values()):
                raise RefereeError(409, "Arena game active")
            self.ledger.reconcile_conservative()
            return self.status()

    async def control(
        self, game_id: str, action: Literal["pause", "resume", "stop"]
    ) -> JsonObject:
        """手停只保留真实 TurnSuspended 前缀并释放下一局，不伪造比赛胜负。"""
        async with self.lock:
            game = self._game(game_id)
            if self._status(game_id) in ("finished", "stopped"):
                raise RefereeError(409, "Arena game ended")
            controller = self._controller()
            if (
                self.admission.strict_errors
                and action == "stop"
                and game.task.done()
                and self.registry.game(game_id).engine.state.status == GameStatus.DEALT
            ):
                game.stopped = True
                return self.status(game_id)
            if action == "resume":
                if self._status(game_id) != "paused" or (
                    "deepseek" in game.players and self.ledger.spending_blocked
                ):
                    raise RefereeError(409, "Arena game cannot resume")
                await self._resume(game_id, controller)
            else:
                await self._suspend(game_id)
                game.stopped = action == "stop"
            return self.status(game_id)

    async def _resume(self, game_id: str, controller: RuntimeController) -> None:
        game = self.games[game_id]
        previous_task = controller.driver_task(game_id)
        game.error = None
        game.started.clear()
        try:
            await game.wait_startup(controller.resume(game_id))
        finally:
            current_task = controller.driver_task(game_id)
            if current_task is not None and current_task is not previous_task:
                self._track(game_id, current_task)
        if current_task is None or current_task is previous_task:
            raise RefereeError(503, "Arena startup unavailable")
        await game.wait_startup(game.started.wait())

    async def _suspend(self, game_id: str) -> None:
        controller = self._controller()
        target = self.games[game_id].turn_id
        try:
            await controller.suspend(game_id)
        except GameBoundaryError:
            current = self.registry.game(game_id).engine.state
            if (
                target is None
                or current.turn is None
                or current.turn.payload.turn_id <= target
                or current.status != GameStatus.PLAYING
                or not self.games[game_id].task.done()
            ):
                raise
            # 原 controller 已停 Task 并 hold；整局暂停意图可绑定刚推进的新回合。
            await controller.suspend(game_id)

    async def live(self, game_id: str) -> JsonObject:
        """seq 是最后已提交事实；同 seq 成本/状态可更新，timeline 不编造增长。"""
        async with self._game(game_id).live_lock:
            state = self.registry.game(game_id).engine.state
            snapshot = build_referee_view(
                state,
                budget=self.registry.active_budget(game_id),
                agents={},
                allow_unknown_budget=True,
            )
            if self.timeline is None:
                raise RefereeError(503, "Arena timeline unavailable")
            # 事实状态必须与编译入口的 state/seq 同时取；await 后只刷新费用元数据。
            snapshot_status = self._status(game_id)
            timeline = await self.timeline.read(game_id)
            status = self.status(game_id)
            thinking = None
            if snapshot_status == "running" and state.turn_open:
                thinking = int(state.next_seat)
            return {
                "game_id": game_id,
                "status": snapshot_status,
                "state": _JSON.validate_python(snapshot),
                "timeline": timeline,
                "seq": state.events[-1].seq,
                "calls": status["calls"],
                "cost_usd": status["cost_usd"],
                "error": status["error"],
                "thinking_seat": thinking,
                "drama_cues": arena_drama(
                    state, timeline, read_snapshot(self.registry.database.path, game_id)
                ),
                "role_labels": public_labels(self.registry.database.path, game_id),
            }

    async def aclose(self) -> None:
        """调用方已封门/排干并关闭 controller；失败不提前释放 ledger 所有权。"""
        self.closing = True
        await self.providers.aclose()
        self.ledger.close()
