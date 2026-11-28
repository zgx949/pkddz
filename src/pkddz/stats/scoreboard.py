"""stats 层的纯榜单入口；IO 和 CLI 挂接由调用边界负责（FR-STAT-01..05）。"""

from collections.abc import Sequence

from pydantic import TypeAdapter

from pkddz.engine import Event
from pkddz.stats._metrics import agent_score
from pkddz.stats._models import (
    AgentScore,
    Diagnostic,
    GameSnapshot,
    RecordedUsage,
    Scoreboard,
    StatsError,
    TeammateRate,
    WinRate,
)
from pkddz.stats._render import render_csv, render_json, render_markdown
from pkddz.stats._selection import intersect_tracks, select_track
from pkddz.stats._validation import validate_games
from pkddz.stats.bootstrap import DEFAULT_BOOTSTRAP, BootstrapConfig
from pkddz.store import GameRecord, JsonObject, LlmCall

__all__ = [
    "AgentScore",
    "Diagnostic",
    "GameSnapshot",
    "RecordedUsage",
    "Scoreboard",
    "StatsError",
    "TeammateRate",
    "WinRate",
    "build_scoreboard",
    "render_csv",
    "render_json",
    "render_markdown",
    "snapshot_game",
]

_EVENT = TypeAdapter(Event)


def snapshot_game(
    game: GameRecord, events: Sequence[JsonObject], calls: Sequence[LlmCall] = ()
) -> GameSnapshot:
    """复制 store 公共读接口返回值并解析冻结事件；坏字段抛验证异常。

    调用方应在同一 SQLite 只读事务内读取元数据、完整事件及全部调用日志。
    本函数不连接数据库，不探测 request/response 中未冻结的 accounting 字段。
    """
    record = game.model_copy(deep=True)
    typed_events = tuple(_EVENT.validate_python(event) for event in events)
    typed_calls = tuple(call.model_copy(deep=True) for call in calls)
    return GameSnapshot(record, typed_events, typed_calls)


def build_scoreboard(
    games: Sequence[GameSnapshot],
    track_id: str,
    *,
    compare_with: str | None = None,
    bootstrap: BootstrapConfig = DEFAULT_BOOTSTRAP,
) -> Scoreboard:
    """按完整六轮座生成榜单；比较时仅取双方完整牌组，输入不变。

    排序为总积分降序、agent_id 升序。无完整牌组保留零计数、None 比率和诊断；
    重复/矛盾事实或赛道不存在抛 StatsError，不挑选或修复持久结果。
    """
    tracks = {track_id, compare_with}
    selected = tuple(item for item in games if item.game.track_id in tracks)
    validated = validate_games(selected)
    own = select_track(validated, track_id)
    deals = own.complete
    diagnostics = own.diagnostics
    if compare_with is not None:
        other = select_track(validated, compare_with)
        deals, excluded = intersect_tracks(track_id, own, other)
        diagnostics = (*diagnostics, *other.diagnostics, *excluded)
    rows = tuple(agent_score(agent, deals, bootstrap) for agent in own.agents)
    ordered = tuple(sorted(rows, key=lambda row: (-row.total_score, row.agent_id)))
    diagnostics = (*diagnostics, *_data_diagnostics(track_id, deals))
    return Scoreboard(
        track_id,
        compare_with,
        tuple(key for key, _ in deals),
        ordered,
        tuple(sorted(diagnostics)),
        bootstrap,
    )


def _data_diagnostics(track: str, deals: Sequence[object]) -> tuple[Diagnostic, ...]:
    if not deals:
        return (Diagnostic("NO_COMPLETE_DEALS", track, "", "没有可排名的共同完整牌组"),)
    return (
        Diagnostic(
            "ACCOUNTING_UNVERIFIED",
            track,
            "",
            "仅账面调用标量；缺冻结完整性证据，不能认定实际 token/费用或已知零费用",
        ),
    )
