"""server 层 showmatch owner：新建活体、共享准入与资源归属。"""

import asyncio
import json
import secrets
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from pkddz.agents import DriverPolicy
from pkddz.engine import bid_events, bid_game
from pkddz.server.arena.arena_session import ArenaSession
from pkddz.server.budget.arena_cost import ArenaBudgetError
from pkddz.server.director.referee_models import RefereeError
from pkddz.server.providers.provider_failure import bid_failure, failure_summary
from pkddz.server.providers.roster_admission import require_roster
from pkddz.server.roles.seat_roles import resolve_snapshot
from pkddz.server.roles.seat_roles_store import write_snapshot
from pkddz.server.runtime.runtime_control import RuntimeController
from pkddz.server.showmatch.live.showmatch_control import ShowmatchControl
from pkddz.server.showmatch.live.showmatch_driver import ShowmatchDriver
from pkddz.server.showmatch.live.showmatch_provider import ShowmatchProviders
from pkddz.server.showmatch.live.showmatch_runtime import (
    ShowmatchClock,
    ShowmatchGame,
    ShowmatchOpening,
)
from pkddz.server.showmatch.showmatch_config import ShowmatchConfig
from pkddz.server.showmatch.showmatch_history import journal_path, read_facts
from pkddz.server.showmatch.showmatch_models import (
    ControlAction,
    ShowmatchCreate,
    ShowmatchStatus,
)
from pkddz.store import JsonObject, showmatch
from pkddz.tournament import canonical_bytes, create_dealset, dealset_id


def new_seed() -> str:
    """只供可信进程注入离线fixture；HTTP不接受seed。"""
    return str(secrets.randbits(64))


@dataclass(frozen=True)
class ShowmatchResources:
    """同服务资源引用，不另开连接、账本、准入锁或controller。"""

    arena: ArenaSession
    config: ShowmatchConfig
    controller: RuntimeController
    clock: ShowmatchClock
    policy: DriverPolicy
    timeout: float
    seed: Callable[[], str] = new_seed


class ShowmatchSession:
    """首版仅AI+Bot；任何旧归档都只能history_readonly。"""

    def __init__(self, resources: ShowmatchResources) -> None:
        """取得新阶段资源所有权，但只借现有ledger/registry/controller。"""
        self.resources = resources
        self.arena, self.config = resources.arena, resources.config
        self.ledger, self.admission = self.arena.ledger, self.arena.admission
        self.providers = ShowmatchProviders(self.arena, resources.clock.utc)
        self.driver = ShowmatchDriver(
            self.providers,
            self.arena.registry,
            resources.controller,
            resources.policy,
            self.admission,
        )
        self.controls = ShowmatchControl(self.driver, resources.timeout)
        self.games: dict[str, ShowmatchGame] = {}
        self.openings: dict[str, ShowmatchOpening] = {}
        self.current: str | None = None
        self.closing = False

    async def create(self, request: ShowmatchCreate) -> ShowmatchStatus:
        """串行准入，一局费用身份贯穿最多三副及原引擎出牌。"""
        async with self.admission.lock:
            if self.closing:
                raise RefereeError(503, "Showmatch unavailable")
            self.admission.require_idle()
            require_roster(
                request.players,
                self.arena.configured_players,
                limited=self.ledger.limit_enabled,
                unpriced_deepseek=not self.arena.provider_settings.current[
                    "deepseek"
                ].priced,
            )
            cap = self._cap(request)
            if "deepseek" in request.players:
                if self.ledger.limit_enabled:
                    self.admission.check_spending()
                if not self.arena.configured or self.providers.blocked():
                    raise RefereeError(503, "Showmatch spending unavailable")
            game_id = "showmatch-" + uuid4().hex
            opening = ShowmatchOpening(
                game_id, request, cap, journal_path(self.config, game_id)
            )
            self.openings[game_id], self.current = opening, game_id
            self.admission.claim(game_id, lambda: opening.metadata()[0])
            try:
                await self._open(opening)
            except BaseException as error:
                self.controls.failed_opening(opening, error)
                if isinstance(error, ArenaBudgetError):
                    message = "Showmatch initialization failed"
                    raise RefereeError(503, message) from error
                raise
            return self.status(game_id)

    async def _open(self, opening: ShowmatchOpening) -> None:
        opening.anchor()
        snapshot = resolve_snapshot(
            opening.game_id,
            opening.request.roles,
            opening.request.players,
            voices=getattr(self.arena, "seat_voices", None),
            enabled=self.arena.config.personas_enabled,
        )
        write_snapshot(self.arena.registry.database.path, snapshot)
        opening.stage = "ledger"
        self.ledger.create(opening.game_id, opening.cap)
        opening.stage = "header"
        header = self._header(opening.game_id, opening.request, opening.cap)
        clock = self.resources.clock
        stamp = bid_events.Stamp(ts=clock.utc(), game_clock_ms=clock.raw())
        opening.stage = "journal"
        opening.owner = showmatch.create_showmatch_journal(
            opening.path, bid_game.create_bid_record(header, stamp)
        )
        game = ShowmatchGame(opening.owner, self.resources.clock)
        opening.game, self.games[opening.game_id] = game, game
        game.banter.names = snapshot.names()
        opening.stage = "register"
        self.providers.register(game)
        opening.stage = "start"
        game.bid.start(stamp)
        opening.stage = "launch"
        self.driver.start(game)
        async with asyncio.timeout(self.resources.timeout):
            await game.ready.wait()
        opening.stage = "ready"

    def _cap(self, request: ShowmatchCreate) -> Decimal:
        cap = self.arena.config.game_cap_usd
        if request.cost_cap_usd is not None:
            try:
                cap = Decimal(request.cost_cap_usd)
            except InvalidOperation:
                raise RefereeError(422, "Invalid Showmatch cap") from None
        if not cap.is_finite() or cap <= 0:
            raise RefereeError(422, "Invalid Showmatch cap")
        if self.ledger.limit_enabled and cap > self.arena.config.game_cap_usd:
            raise RefereeError(422, "Invalid Showmatch cap")
        return cap

    def _header(
        self, game_id: str, request: ShowmatchCreate, cap: Decimal
    ) -> bid_events.Header:
        seed = self.resources.seed()
        dealset = create_dealset(seed, 3)
        roster = tuple(
            self._roster(game_id, index, kind)
            for index, kind in enumerate(request.players)
        )
        return bid_events.Header.model_validate(
            {
                "game_id": game_id,
                "seed_text": seed,
                "dealset_id": dealset_id(dealset),
                "dealset_json": json.loads(canonical_bytes(dealset)),
                "first_caller": bid_events.first_caller(seed),
                "roster": roster,
                "game_cap_usd": format(cap, "f"),
                "model_config_digest": showmatch.digest(
                    {
                        "model": self.arena.config.model_id,
                        "params": self.providers.params(),
                        "price": str(self.arena.config.input_price_per_m_usd),
                        "output_price": str(self.arena.config.output_price_per_m_usd),
                        "context_tokens": self.arena.config.context_tokens,
                    }
                ),
            }
        )

    def _roster(self, game_id: str, index: int, kind: str) -> bid_events.RosterSeat:
        actor_kind, model_id = "bot", None
        if kind in self.arena.provider_settings.current:
            actor_kind, model_id = (
                "model",
                self.arena.provider_settings.current[kind].model_id,
            )
        return bid_events.RosterSeat.model_validate(
            {
                "physical_seat": index,
                "participant_id": f"{game_id}:p{index}",
                "actor_kind": actor_kind,
                "provider": kind,
                "model_id": model_id,
                "display_name": kind,
            }
        )

    def metadata(self, game_id: str) -> tuple[str, str | None]:
        """GET只读活体元数据；未知ID不惰性附着运行时。"""
        opening = self.openings.get(game_id)
        if opening is None:
            return "history_readonly", None
        status, error = opening.metadata()
        if error is None and opening.game is not None:
            error = failure_summary(self.arena.registry.database.path, game_id)
            if error is None:
                error = bid_failure(opening.game.owner.journal)
        return status, error

    def status(self, game_id: str) -> ShowmatchStatus:
        """游标来自真实双流只读前缀，而非Task进度或假增长。"""
        cursor: JsonObject | None = None
        try:
            facts = read_facts(
                self.arena.registry.database.path, self.config, game_id, verify=False
            )
            engine_seq = None
            if facts.events:
                engine_seq = facts.events[-1].seq
            cursor = {
                "journal_seq": facts.journal.records[-1].seq,
                "engine_seq": engine_seq,
            }
        except (OSError, ValueError, sqlite3.Error):
            opening = self.openings.get(game_id)
            if opening is None or opening.failure is None:
                raise
            if not opening.journal_unconfirmed():
                raise
        status, _error = self.metadata(game_id)
        reply: JsonObject = {"game_id": game_id, "status": status, "cursor": cursor}
        return ShowmatchStatus.model_validate(reply)

    def service_status(self) -> JsonObject:
        """无活局时active=null；没有真人会话或capability列表。"""
        active = None
        if self.current is not None:
            active = self.status(self.current).model_dump(mode="json")
        return {"enabled": True, "active": active}

    async def control(self, game_id: str, action: ControlAction) -> ShowmatchStatus:
        """只控制本活体；重启归档、终态和未确认取消不能开新入口。"""
        async with self.admission.lock:
            if self.closing:
                raise RefereeError(503, "Showmatch unavailable")
            opening = self.openings.get(game_id)
            if opening is not None and opening.failure is not None:
                if action != "stop" or opening.stopped:
                    raise RefereeError(409, "Showmatch initialization failed")
                await self.controls.stop_opening(opening)
                return self.status(game_id)
            game = self.games.get(game_id)
            if game is None:
                raise RefereeError(409, "history_readonly")
            if game.bid.state.status in ("STOPPED", "FINISHED") and game.error is None:
                raise RefereeError(409, "Showmatch ended")
            try:
                await self.controls.apply(game, action)
            except BaseException as error:
                game.failure = error
                game.error = "本场控制尚未完成，请重试停止；停止后可核销解封并开始新局"
                raise
            return self.status(game_id)

    async def quiesce(self) -> None:
        """DB关闭之前封门并排干自己持续bid/bridge写者，不关借来的DB。"""
        self.closing = True
        self.admission.closing = True
        async with self.admission.lock:
            for game in self.games.values():
                game.closing, game.holding = True, True
                await self.controls.join_bid(game)
            for opening in self.openings.values():
                self.controls.block_opening(opening)

    async def aclose(self) -> None:
        """controller已排干后关自有SDK/sidecar，ledger仍由Arena最终关闭。"""
        await self.providers.aclose()
        for opening in self.openings.values():
            opening.close()
