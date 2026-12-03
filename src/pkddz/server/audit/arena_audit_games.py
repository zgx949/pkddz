"""近期对局只读汇总；合并 canonical SQLite 与竞叫 sidecar。"""

import sqlite3
from contextlib import closing

from pkddz.engine import bid_reducer
from pkddz.server.audit.agent_logs import AgentLogs
from pkddz.store import JsonObject, redact_dialogue, showmatch

_MODELS_ONLY = (
    " AND COALESCE(json_extract(request_json, '$.model_id'), '') "
    "NOT IN ('greedy_bot', 'random_bot')"
)


def recent_games(logs: AgentLogs, limit: int) -> JsonObject:
    """只以 mode=ro 打开现有库；列表查询不创建或附着运行时。"""
    with closing(
        sqlite3.connect(
            f"{logs.resources.database.absolute().as_uri()}?mode=ro", uri=True
        )
    ) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
        connection.execute("BEGIN")
        rows = connection.execute(
            "SELECT id, track_id, status, started_at, finished_at FROM games "
            "ORDER BY started_at DESC, id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        games = {
            row["id"]: {
                "game_id": row["id"],
                "track_id": row["track_id"],
                "status": row["status"],
                "started_at": row["started_at"],
                "finished_at": row["finished_at"],
            }
            for row in rows
        }
        _journals(logs, games)
        selected = sorted(
            games.values(),
            key=lambda row: (str(row.get("started_at") or ""), str(row["game_id"])),
            reverse=True,
        )[:limit]
        return {"games": [_summary(connection, logs, game) for game in selected]}


def _journals(logs: AgentLogs, games: dict[str, JsonObject]) -> None:
    directory = logs.resources.agent_journals
    if directory is None:
        return
    for path in directory.glob("showmatch-*.json"):
        journal = logs._journal(path.stem)
        if journal is None:
            continue
        state = bid_reducer.fold_bid(journal.records)
        finished = None
        if state.status in ("FINISHED", "STOPPED"):
            finished = journal.records[-1].ts
        games[path.stem] = {
            "game_id": path.stem,
            "track_id": "arena-showmatch-v1",
            "status": state.status,
            "started_at": journal.records[0].ts,
            "finished_at": finished,
        }


def _summary(
    connection: sqlite3.Connection, logs: AgentLogs, game: JsonObject
) -> JsonObject:
    game_id = str(game["game_id"])
    counts = connection.execute(
        "SELECT COUNT(*), COALESCE(SUM(error IS NOT NULL), 0) "
        "FROM llm_calls WHERE game_id = ?" + _MODELS_ONLY,
        (game_id,),
    ).fetchone()
    rows = connection.execute(
        "SELECT DISTINCT json_extract(request_json, '$.model_id') AS model "
        "FROM llm_calls WHERE game_id = ?" + _MODELS_ONLY,
        (game_id,),
    ).fetchall()
    models = {
        _model(row["model"], logs.secrets) for row in rows if row["model"] is not None
    }
    call_count, error_count = counts
    journal = logs._journal(game_id)
    if journal is not None:
        bid_calls = [
            record for record in journal.records if record.type == "BidCallAudited"
        ]
        call_count += len(bid_calls)
        error_count += sum(_bid_error(record) for record in bid_calls)
        state = bid_reducer.fold_bid(journal.records)
        models.update(
            seat.model_id for seat in state.header.roster if seat.model_id is not None
        )
    return {
        **game,
        "call_count": call_count,
        "error_count": error_count,
        "models": sorted(models),
    }


def _bid_error(record: showmatch.Record) -> bool:
    payload = showmatch.thaw_json(record.payload)
    if not isinstance(payload, dict):
        return False
    call = payload.get("call")
    return isinstance(call, dict) and call.get("error") is not None


def _model(value: object, secrets: tuple[str, ...]) -> str:
    """必须先脱敏再裁剪，避免超长凭据在型号中被裁成不可识别的前缀。"""
    return str(redact_dialogue(str(value), secrets))[:128]
