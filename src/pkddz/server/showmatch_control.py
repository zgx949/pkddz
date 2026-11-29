"""server 层竞叫 Task 排干与双阶段显式控制；保留所有不确定资源归属。"""

import asyncio

from pkddz.agents import bid_tools
from pkddz.engine import GameBoundaryError, GameStatus
from pkddz.server.referee_models import RefereeError
from pkddz.server.showmatch_driver import ShowmatchDriver
from pkddz.server.showmatch_models import ControlAction
from pkddz.server.showmatch_runtime import ShowmatchGame


class ShowmatchControl:
    """调用方持服务唯一 admission 锁；先封驱动，再等待同一工具锁。"""

    def __init__(self, driver: ShowmatchDriver, timeout: float) -> None:
        """复用服务已验证的有限 stop_timeout_s。"""
        self.driver, self.timeout = driver, timeout

    async def join_bid(self, game: ShowmatchGame) -> None:
        """取消不等于完成；有界后仍未done须保留Task、owner与DB租约。"""
        task = game.task
        if task is None or task.done():
            return
        task.cancel()
        await asyncio.wait({task}, timeout=self.timeout)
        if not task.done():
            game.error = "Showmatch control unavailable"
            raise RefereeError(503, "Showmatch control unavailable")

    async def apply(self, game: ShowmatchGame, action: ControlAction) -> None:
        """手停只停止本表演，不伪造正式出牌输赢或释放未知预留。"""
        if action == "resume":
            await self._resume(game)
            return
        game.holding = True
        state = game.bid.state
        if state.status == "PLAYING" or state.resume_status == "PLAYING":
            await self._pause_play(game)
        else:
            await self.join_bid(game)
            await self._pause_bid(game)
        if action == "stop":
            game.bid.stop(game.stamp())
            game.error = None

    async def _pause_bid(self, game: ShowmatchGame) -> None:
        async with game.lock:
            if game.active is not None:
                game.active.budget.suspend()
            if game.bid.state.status in ("ACTIVE", "LOCKED"):
                game.bid.suspend(game.stamp())

    async def _pause_play(self, game: ShowmatchGame) -> None:
        controller, registry = self.driver.controller, self.driver.registry
        runtime = registry.game(game.game_id)
        if runtime.engine.state.status == GameStatus.PLAYING:
            try:
                await controller.suspend(game.game_id)
            except GameBoundaryError:
                if runtime.engine.state.status != GameStatus.PLAYING:
                    raise
                await controller.suspend(game.game_id)
        if game.play_task is not None and not game.play_task.done():
            raise RefereeError(503, "Showmatch control unavailable")
        game.play_clock = runtime.engine.state.events[-1].game_clock_ms
        if game.bid.state.status == "PLAYING":
            turn = runtime.engine.state.turn
            turn_id = None
            if turn is not None:
                turn_id = turn.payload.turn_id
            bid_tools.append_bid(
                game.owner,
                game.stamp(),
                "ShowmatchSuspended",
                {
                    "phase": None,
                    "decision_id": None,
                    "play_turn_id": turn_id,
                    "cause": "manual",
                    "remaining_budget": None,
                },
            )

    async def _resume(self, game: ShowmatchGame) -> None:
        providers = self.driver.providers
        if (
            game.bid.state.status != "SUSPENDED"
            or providers.blocked()
            or providers.pending()
        ):
            raise RefereeError(409, "Showmatch cannot resume")
        if game.bid.state.resume_status == "PLAYING":
            await self.driver.controller.resume(game.game_id)
            task = self.driver.controller.driver_task(game.game_id)
            if task is None or task is game.play_task:
                raise RefereeError(503, "Showmatch startup unavailable")
            game.bid.resume(game.stamp())
            game.error, game.holding = None, False
            self.driver.track_play(game, task)
            return
        game.require_resume()
        await self._resume_bid(game)
        game.error = None
        self.driver.start(game)

    async def _resume_bid(self, game: ShowmatchGame) -> None:
        state = game.bid.state
        seat = state.actor_seat
        if seat is None:
            game.bid.resume(game.stamp())
            return
        gate = game.boundaries.get(seat)
        if gate is not None and gate.suspension_seq == state.suspension_seq:
            agent = game.agents.get(seat)
            if agent is None:
                raise ValueError("缺少暂停的模型实例")
            await agent.resume()
            return
        game.bid.resume(game.stamp())
        if game.active is not None:
            game.active.budget.resume()
