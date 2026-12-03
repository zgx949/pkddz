"""驱动完成后的只读状态归因，费用故障不覆盖供应商故障。"""

import asyncio
from typing import TYPE_CHECKING

from pkddz.engine import GameState, GameStatus
from pkddz.server.budget.arena_cost import ArenaBudgetExhaustedError
from pkddz.server.providers.provider_failure import failure_summary

if TYPE_CHECKING:
    from pkddz.server.arena.arena_session import ArenaSession

_TERMINAL = (GameStatus.FINISHED, GameStatus.FORFEITED)


def settle_game(
    session: "ArenaSession", game_id: str, task: asyncio.Task[GameState]
) -> None:
    """沿用完成/费用状态判定，只用安全摘要补充真实故障。"""
    game = session.games[game_id]
    if task is not game.task:
        return
    game.started.set()
    state = session.registry.game(game_id).engine.state
    failed = not task.cancelled() and task.exception() is not None
    exhausted = (
        session.controller is not None
        and session.controller.provider_exhausted(game_id)
    )
    if not session.ledger.spending_blocked and (
        exhausted
        or (failed and isinstance(task.exception(), ArenaBudgetExhaustedError))
    ):
        game.stopped = True
        game.error = "请求失败或预算不足；费用已保守核销，可调预算并开始新局"
    elif failed or state.status not in (*_TERMINAL, GameStatus.SUSPENDED):
        game.error = "Arena execution paused; explicit control required"
    if exhausted or (
        failed
        and not isinstance(task.exception(), (OSError, ArenaBudgetExhaustedError))
    ):
        summary = failure_summary(session.registry.database.path, game_id)
        if summary is not None:
            game.error = summary
    if (
        state.status == GameStatus.DEALT
        and session.current == game_id
        and not session.admission.strict_errors
    ):
        session.current = None
        session.admission.release(game_id)
