"""server 层Arena只读运行状态投影，不推动比赛。"""

from pkddz.engine import GameState, GameStatus
from pkddz.server.arena.arena_config import _Game


def game_status(state: GameState, game: _Game) -> str:
    """按既有事实/停止意图/任务状态报告，不把未知费用冒充比赛结果。"""
    if state.status in (GameStatus.FINISHED, GameStatus.FORFEITED):
        return "finished"
    if game.stopped:
        return "stopped"
    if state.status == GameStatus.SUSPENDED:
        return "paused"
    status = "running"
    if game.error is not None or (game.started.is_set() and game.task.done()):
        status = "error"
    return status
