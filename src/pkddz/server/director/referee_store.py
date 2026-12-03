"""T24 只读 SQLite→真实 fold→白名单投影；不使用缓存伪装全知状态。"""

from contextlib import closing
from pathlib import Path

from pydantic import TypeAdapter

from pkddz.engine import Event, GameState, GameStatus, build_referee_view, fold
from pkddz.server.director.referee_files import require_id
from pkddz.server.director.referee_models import RefereeError, RefereeResources
from pkddz.store import JsonObject, list_games, open_database, read_events, read_game

_EVENT = TypeAdapter(Event)
_TERMINAL = frozenset((GameStatus.FINISHED, GameStatus.FORFEITED))
_AGENT_FIELDS = frozenset(
    (
        "id",
        "provider",
        "model_id",
        "params",
        "prompt_version",
        "config_hash",
        "display_name",
        "character",
        "voice",
    )
)


def game_events(database: Path, game_id: str, *, from_seq: int = 0) -> list[JsonObject]:
    """读取存在游戏的事件；未知游戏与空事件流不混同，游标包含边界。"""
    require_id(game_id)
    _require_database(database)
    with closing(open_database(database)) as connection:
        if read_game(connection, game_id) is None:
            raise RefereeError(404, "Game not found")
        return read_events(connection, game_id, from_seq=from_seq)


def game_state(database: Path, game_id: str) -> GameState:
    """真实类型化并折叠存储事实；损坏事实向上报错，不返回缓存替身。"""
    raw = game_events(database, game_id)
    return fold([_EVENT.validate_python(event) for event in raw])


def referee_view(resources: RefereeResources, state: GameState) -> JsonObject:
    """只通过 engine 独立裁判出口投影，选手配置再作字段白名单。"""
    snapshot = resources.snapshot(state)
    agents = {key: _agent(value) for key, value in snapshot.agents.items()}
    view = build_referee_view(
        state,
        budget=snapshot.budget,
        agents=agents,
        allow_unknown_budget=snapshot.allow_unknown_budget,
    )
    return TypeAdapter(JsonObject).validate_python(view)


def _agent(value: object) -> JsonObject:
    if not isinstance(value, dict):
        raise RefereeError(503, "Invalid trusted agent configuration")
    return {key: value[key] for key in _AGENT_FIELDS if key in value}


def games(resources: RefereeResources, track_id: str | None) -> list[JsonObject]:
    """按 store 稳定顺序列局；状态和结果使用事件事实更新响应。"""
    if track_id is not None:
        require_id(track_id)
        if track_id not in {track.id for track in resources.tracks}:
            raise RefereeError(404, "Track not found")
    _require_database(resources.database)
    with closing(open_database(resources.database)) as connection:
        records = list_games(connection)
    selected = records
    if track_id is not None:
        selected = [record for record in records if record.track_id == track_id]
    return [
        _game(resources.database, record.model_dump(mode="json")) for record in selected
    ]


def _game(database: Path, record: JsonObject) -> JsonObject:
    game_id = record["id"]
    if not isinstance(game_id, str):
        raise RefereeError(503, "Invalid stored game")
    state = game_state(database, game_id)
    record["status"] = state.status.value
    record["result"] = None
    if state.result is not None:
        record["result"] = state.result.payload.model_dump(mode="json")
    return record


def tracks(resources: RefereeResources) -> list[JsonObject]:
    """可信目录与真实局状态汇总进度，不暴露完整赛道配置。"""
    return [_track(resources, track.id, track.name) for track in resources.tracks]


def _track(resources: RefereeResources, track_id: str, name: str) -> JsonObject:
    records = games(resources, track_id)
    finished = sum(record["status"] in _TERMINAL for record in records)
    return {"id": track_id, "name": name, "total": len(records), "finished": finished}


def _require_database(path: Path) -> None:
    if not path.is_file():
        raise RefereeError(503, "Database unavailable")


def game_states(database: Path) -> tuple[GameState, ...]:
    """取得首次导演连接时的已提交历史边界，不创建缺失数据库。"""
    _require_database(database)
    with closing(open_database(database)) as connection:
        records = list_games(connection)
    return tuple(game_state(database, record.id) for record in records)
