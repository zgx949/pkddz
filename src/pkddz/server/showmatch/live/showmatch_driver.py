"""server 层唯一 bid 循环；play 始终委托既有 RuntimeController。"""

import asyncio
import logging
from functools import partial
from typing import Literal

from pydantic import TypeAdapter

from pkddz.agents import DriverPolicy, TurnOutcome, bid_bots, bid_tools
from pkddz.engine import Event, GameState, GameStatus, bid_observation
from pkddz.server.arena.arena_admission import SessionAdmission
from pkddz.server.budget.arena_cost import ArenaBudgetExhaustedError
from pkddz.server.providers.provider_failure import (
    bid_failure,
    classify_failure,
    failure_summary,
)
from pkddz.server.runtime.runtime_control import RuntimeController
from pkddz.server.runtime.runtime_registry import RuntimeRegistry
from pkddz.server.showmatch.live.showmatch_provider import ShowmatchProviders
from pkddz.server.showmatch.live.showmatch_runtime import ShowmatchGame
from pkddz.server.showmatch.showmatch_bridge import attach_play
from pkddz.store import read_events, read_game

_EVENTS = TypeAdapter(tuple[Event, ...])
_LOGGER = logging.getLogger(__name__)


class ShowmatchDriver:
    """只持新 owner 的阶段任务，不创建第二出牌循环或通用agent框架。"""

    def __init__(
        self,
        providers: ShowmatchProviders,
        registry: RuntimeRegistry,
        controller: RuntimeController,
        policy: DriverPolicy,
        admission: SessionAdmission,
    ) -> None:
        """借原唯一 controller/registry 和同服务 admission。"""
        self.providers, self.registry, self.controller = providers, registry, controller
        self.policy, self.admission = policy, admission

    def start(self, game: ShowmatchGame) -> None:
        """同步保留唯一 Task 槽；请求取消不会丢失 owner。"""
        if game.closing or (game.task is not None and not game.task.done()):
            raise ValueError("Showmatch driver active or closed")
        game.holding = False
        game.ready.clear()
        game.task = asyncio.create_task(self._run(game))
        game.task.add_done_callback(partial(self._settled, game))

    async def _run(self, game: ShowmatchGame) -> None:
        game.ready.set()
        while game.bid.state.status == "ACTIVE" and not game.holding:
            boundary = self._boundary(game)
            if (
                game.bid.state.header.roster[boundary.binding.seat].actor_kind
                == "model"
            ):
                agent = self.providers.bid_agent(game, boundary)
                result = await agent.run_turn(
                    boundary.binding.runtime,
                    boundary.observation().model_dump(mode="json"),
                    self.policy,
                )
            else:
                result = await bid_bots.run_bid_bot(
                    bid_bots.BidBotTurn(
                        boundary.binding.runtime,
                        boundary,
                        boundary.observation(),
                        self.policy,
                    )
                )
            if result != TurnOutcome.ACCEPTED:
                if result == TurnOutcome.SUSPENDED:
                    game.error = self._failure(game)
                if result == TurnOutcome.SUSPENDED and not self.providers.blocked():
                    self._provider_stopped(game)
                return
        if game.bid.state.status == "LOCKED" and not game.holding:
            async with self.admission.lock:
                if not game.closing and not game.holding:
                    attach_play(game, self.registry.database.connection)
                    self.track_play(game, self.controller.launch(game.game_id))

    def _boundary(self, game: ShowmatchGame) -> bid_tools.BidPlayerBoundary:
        binding = game.binding(self.providers.blocked, self.providers.pending)
        seat = binding.seat
        if seat not in game.boundaries:
            game.boundaries[seat] = bid_tools.BidPlayerBoundary(binding)
        else:
            game.boundaries[seat].rebind(binding)
        return game.boundaries[seat]

    def _settled(self, game: ShowmatchGame, task: asyncio.Task[None]) -> None:
        game.ready.set()
        if not task.cancelled() and task.exception() is not None:
            game.failure = task.exception()
            if self._accounted_failure(game):
                self._provider_stopped(game)
                return
            game.error = self._failure(game)

    def track_play(self, game: ShowmatchGame, task: asyncio.Task[GameState]) -> None:
        """只追踪公开 launch/driver_task 返回值，不读 controller 私有字典。"""
        game.play_task = task
        task.add_done_callback(partial(self._play_settled, game))

    def _play_settled(self, game: ShowmatchGame, task: asyncio.Task[GameState]) -> None:
        if task is not game.play_task or game.closing or game.holding:
            return
        if task.cancelled():
            game.error = self._failure(game)
            return
        if task.exception() is not None:
            game.failure = task.exception()
            if self._accounted_failure(game):
                self._stop_failed_play(game)
                return
            game.error = self._failure(game)
            return
        try:
            self.publish_play(game, task.result())
            if self.controller.provider_exhausted(game.game_id) and not (
                self.providers.blocked()
            ):
                self._provider_stopped(game)
        except BaseException as error:
            # 同步发布的失败属于game，绝不逃逸到event-loop或另造无主Task。
            game.failure = error
            _LOGGER.exception("Showmatch publication failed; explicit control required")

    def _provider_stopped(self, game: ShowmatchGame) -> None:
        summary = self._failure(game)
        try:
            game.bid.stop(game.stamp())
        except BaseException as error:
            game.failure, game.error = error, "本场停止尚未确认，请重试停止本场"
            _LOGGER.exception("Showmatch stop unconfirmed")
            return
        game.notice = "请求失败或预算不足；费用已保守核销，可调预算并开始新局"
        game.error = None
        if summary is not None:
            game.notice = summary

    def _failure(self, game: ShowmatchGame) -> str:
        if isinstance(game.failure, ArenaBudgetExhaustedError):
            return "预算不足；费用已保守核销，可调预算并开始新局"
        summary = failure_summary(self.registry.database.path, game.game_id)
        if summary is None:
            summary = bid_failure(game.owner.journal)
        if summary is None:
            summary = classify_failure(str(game.failure))
        return summary

    def _stop_failed_play(self, game: ShowmatchGame) -> None:
        try:
            self.publish_play(game, self.registry.game(game.game_id).engine.state)
        except BaseException as error:
            game.failure, game.error = error, "本场停止尚未确认，请重试停止本场"
            _LOGGER.exception("Showmatch suspension unconfirmed")
            return
        self._provider_stopped(game)

    def _accounted_failure(self, game: ShowmatchGame) -> bool:
        return (
            not self.providers.blocked()
            and not self.providers.pending()
            and bool(self.providers.arena.ledger.conservative(game.game_id))
            and game.bid.state.status in ("SUSPENDED", "PLAYING")
        )

    def publish_play(
        self,
        game: ShowmatchGame,
        state: GameState,
        *,
        cause: Literal["provider_error", "manual"] = "provider_error",
    ) -> None:
        """原Task结果的同步持久边界；显式控制可重试，零SDK/新Task。"""
        message = "Showmatch suspension unconfirmed"
        if state.status in (GameStatus.FINISHED, GameStatus.FORFEITED):
            message = "Showmatch finish unconfirmed"
        try:
            game.play_clock = state.events[-1].game_clock_ms
            if state.status in (GameStatus.FINISHED, GameStatus.FORFEITED):
                self._finish(game)
            elif state.status == GameStatus.SUSPENDED or (
                state.status == GameStatus.DEALT and cause == "manual"
            ):
                self._suspended_play(game, state, cause)
            else:
                raise ValueError("Showmatch play outcome unconfirmed")
        except BaseException as error:
            game.failure, game.error = error, message
            raise
        game.error = None
        if state.status == GameStatus.SUSPENDED and cause == "provider_error":
            game.error = self._failure(game)

    def _finish(self, game: ShowmatchGame) -> None:
        connection = self.registry.database.connection
        actual = read_game(connection, game.game_id)
        events = _EVENTS.validate_python(read_events(connection, game.game_id))
        if actual is None:
            raise ValueError("canonical game missing")
        if game.bid.state.status == "FINISHED":
            bid_observation.verify_play(game.bid.state, actual, events)
        else:
            game.bid.finish(actual, events, game.stamp())

    def _suspended_play(
        self,
        game: ShowmatchGame,
        state: GameState,
        cause: Literal["provider_error", "manual"],
    ) -> None:
        domain = game.bid.state
        if domain.status == "SUSPENDED" and domain.resume_status == "PLAYING":
            return
        if domain.status != "PLAYING":
            raise ValueError("Showmatch play phase unconfirmed")
        turn_id = None
        if state.turn is not None:
            turn_id = state.turn.payload.turn_id
        bid_tools.append_bid(
            game.owner,
            game.stamp(),
            "ShowmatchSuspended",
            {
                "phase": None,
                "decision_id": None,
                "play_turn_id": turn_id,
                "cause": cause,
                "remaining_budget": None,
            },
        )
