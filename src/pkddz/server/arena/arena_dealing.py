"""Arena 首次发牌窗口装配；只在正式事实提交后委托公开覆盖入口。"""

import asyncio
from typing import Protocol

from pkddz.engine import GameState
from pkddz.server.arena.arena_config import ArenaConfig, Players, _Game
from pkddz.server.director.referee_models import InsertPause, Overrides, RefereeError
from pkddz.server.director.referee_timeline import RefereeTimeline
from pkddz.server.roles.seat_roles_store import read_snapshot
from pkddz.server.runtime.runtime_control import RuntimeController
from pkddz.server.runtime.runtime_registry import RuntimeRegistry


class DealingSession(Protocol):
    """锁内初始化所需的 Arena 资源；不取得 current 或费用预留能力。"""

    @property
    def config(self) -> ArenaConfig:
        """读取共享在线预算。"""
        ...

    registry: RuntimeRegistry
    timeline: RefereeTimeline | None
    games: dict[str, _Game]


class _InitializingGame(_Game):
    """仅供 presentations 回查；Arena 公共入口必须拒绝，不能结算此 Task。"""


async def launch_dealt_game(
    session: DealingSession,
    game_id: str,
    players: Players,
    controller: RuntimeController,
) -> asyncio.Task[GameState]:
    """调用方持 Arena 锁且已提交 Created/Dealt；覆盖成功后才启动驱动。

    默认零窗口保留原 launch 路径。初始化失败抛固定 503，保留原异常链、
    已提交事实及 RefereeTimeline 自己拥有的 Q021 隔离和磁盘证据。
    """
    if session.config.deal_animation_ms > 0:
        await _initialize_pause(session, game_id, players)
    return controller.launch(game_id)


async def _initialize_pause(
    session: DealingSession, game_id: str, players: Players
) -> None:
    timeline = session.timeline
    if timeline is None:
        raise RefereeError(503, "Arena initialization unavailable")
    # save 编译时回查 presentations，须先登记席位；此 Task 只初始化，不驱动比赛。
    task = asyncio.create_task(
        _save_pause(
            timeline, game_id, session.config.deal_animation_ms, session.registry
        )
    )
    session.games[game_id] = _InitializingGame(players, task)
    try:
        (result,) = await asyncio.gather(task, return_exceptions=True)
    finally:
        # 无论成功、失败或请求取消，临时席位都不成为可复用的 Arena 会话。
        del session.games[game_id]
    if isinstance(result, BaseException):
        raise RefereeError(503, "Arena initialization unavailable") from result


async def _save_pause(
    timeline: RefereeTimeline,
    game_id: str,
    duration_ms: int,
    registry: RuntimeRegistry,
) -> GameState:
    roles = read_snapshot(registry.database.path, game_id)
    revision = 1
    if roles is not None:
        revision = roles.revision()
    await timeline.save(
        game_id,
        Overrides(
            base_rev=revision,
            edits=(
                InsertPause(
                    op="insert_pause", event_seq=1, after=True, duration_ms=duration_ms
                ),
            ),
        ),
    )
    return registry.game(game_id).engine.state
