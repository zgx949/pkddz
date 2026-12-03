"""server 层竞叫 Task 排干与双阶段显式控制；保留所有不确定资源归属。"""

import asyncio
from pathlib import Path

from pkddz.engine import GameBoundaryError, GameStatus
from pkddz.server.director.referee_models import RefereeError
from pkddz.server.showmatch.live.showmatch_driver import ShowmatchDriver
from pkddz.server.showmatch.live.showmatch_runtime import (
    ShowmatchGame,
    ShowmatchOpening,
    directory_identity,
)
from pkddz.server.showmatch.showmatch_models import ControlAction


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
            game.error = "对局请求仍在收尾，请稍后重试停止；确认停止后可核销解封"
            raise RefereeError(503, game.error)

    def failed_opening(self, opening: ShowmatchOpening, error: BaseException) -> None:
        """保留初始化原失败；阻断落盘失败另存，不掩盖原异常。"""
        opening.fail(error)
        try:
            self.block_opening(opening)
        except RefereeError:
            return

    def block_opening(self, opening: ShowmatchOpening) -> None:
        """未知持久结果只走原uncertain，失败保留占位供显式close重试。"""
        if not opening.uncertain or opening.blocking_confirmed:
            return
        try:
            self.driver.providers.arena.ledger.uncertain()
        except BaseException as error:
            opening.block_failure = error
            raise RefereeError(503, "Showmatch initialization unconfirmed") from error
        opening.blocking_confirmed = True

    async def stop_opening(self, opening: ShowmatchOpening) -> None:
        """显式终止仅关闭可证明安静的资源；不制造不存在的领域事件。"""
        self.block_opening(opening)
        game = opening.game
        if game is not None:
            game.holding = True
            await self.join_bid(game)
        self._quiet_opening(opening)
        if game is not None:
            await self.apply(game, "stop")
        else:
            opening.close()
        opening.stopped = True

    def _quiet_opening(self, opening: ShowmatchOpening) -> None:
        providers = self.driver.providers
        ledger, game = providers.arena.ledger, opening.game
        if providers.pending() or (
            opening.uncertain and not opening.blocking_confirmed
        ):
            raise RefereeError(503, "Showmatch initialization unconfirmed")
        if game is not None and any(
            task is not None and not task.done() for task in (game.task, game.play_task)
        ):
            raise RefereeError(503, "Showmatch initialization active")
        if opening.game_id in ledger.game_ids():
            calls, cost, reserved, _cap = ledger.game(opening.game_id)
            if reserved or cost is None or (game is None and (calls or cost)):
                raise RefereeError(503, "Showmatch initialization unconfirmed")
        if opening.owner is not None:
            opening.owner.validate()
            return
        if (
            opening.namespace != directory_identity(opening.path.parent)
            or not _absent(opening.path)
            or not _absent(Path(str(opening.path) + ".lock"))
        ):
            raise RefereeError(503, "Showmatch initialization unconfirmed")

    async def apply(self, game: ShowmatchGame, action: ControlAction) -> None:
        """手停只停止本表演，不伪造正式出牌输赢或释放未知预留。"""
        if action == "resume":
            await self._resume(game)
            return
        game.holding = True
        state = game.bid.state
        if state.status in ("FINISHED", "STOPPED"):
            if state.status == "FINISHED":
                self.driver.publish_play(
                    game, self.driver.registry.game(game.game_id).engine.state
                )
            else:
                game.error = None
            return
        if state.status == "PLAYING" or state.resume_status == "PLAYING":
            await self._pause_play(game)
        else:
            await self.join_bid(game)
            await self._pause_bid(game)
        if action == "stop" and game.bid.state.status != "FINISHED":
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
            raise RefereeError(503, "出牌请求仍在收尾，请稍后重试停止")
        self.driver.publish_play(game, runtime.engine.state, cause="manual")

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


def _absent(path: Path) -> bool:
    try:
        path.lstat()
    except FileNotFoundError:
        return True
    return False
