"""server 层唯一 bid 循环；play 始终委托既有 RuntimeController。"""

import asyncio
from functools import partial

from pydantic import TypeAdapter

from pkddz.agents import DriverPolicy, TurnOutcome, bid_bots, bid_tools
from pkddz.engine import Event, GameState, GameStatus
from pkddz.server.arena_admission import SessionAdmission
from pkddz.server.runtime_control import RuntimeController
from pkddz.server.runtime_registry import RuntimeRegistry
from pkddz.server.showmatch_bridge import attach_play
from pkddz.server.showmatch_provider import ShowmatchProviders
from pkddz.server.showmatch_runtime import ShowmatchGame
from pkddz.store import read_events, read_game

_EVENTS = TypeAdapter(tuple[Event, ...])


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
            game.error = "Showmatch execution paused; explicit control required"

    def track_play(self, game: ShowmatchGame, task: asyncio.Task[GameState]) -> None:
        """只追踪公开 launch/driver_task 返回值，不读 controller 私有字典。"""
        game.play_task = task
        task.add_done_callback(partial(self._play_settled, game))

    def _play_settled(self, game: ShowmatchGame, task: asyncio.Task[GameState]) -> None:
        if task is not game.play_task or game.closing or game.holding:
            return
        if task.cancelled():
            game.error = "Showmatch execution paused; explicit control required"
            return
        if task.exception() is not None:
            game.failure = task.exception()
            game.error = "Showmatch execution paused; explicit control required"
            return
        state = task.result()
        game.play_clock = state.events[-1].game_clock_ms
        if state.status in (GameStatus.FINISHED, GameStatus.FORFEITED):
            self._finish(game)
        elif state.status == GameStatus.SUSPENDED:
            self._suspended_play(game, state)
        else:
            game.error = "Showmatch execution paused; explicit control required"

    def _finish(self, game: ShowmatchGame) -> None:
        try:
            connection = self.registry.database.connection
            actual = read_game(connection, game.game_id)
            events = _EVENTS.validate_python(read_events(connection, game.game_id))
            if actual is None:
                raise ValueError("canonical game missing")
            game.bid.finish(actual, events, game.stamp())
        except BaseException as error:
            game.failure = error
            game.error = "Showmatch finish unconfirmed"
            raise

    def _suspended_play(self, game: ShowmatchGame, state: GameState) -> None:
        if game.bid.state.status != "PLAYING":
            return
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
                "cause": "provider_error",
                "remaining_budget": None,
            },
        )
