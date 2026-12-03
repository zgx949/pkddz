"""裁判专用只读 Agent 日志；合并 sidecar 与 SQLite，无付费调用。"""

import sqlite3
from contextlib import closing
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from starlette.responses import JSONResponse

from pkddz.engine import bid_events
from pkddz.server.audit.agent_log_view import call_entry, object_value, present
from pkddz.server.director.referee_auth import RefereeAuthenticator
from pkddz.server.director.referee_files import require_id
from pkddz.server.director.referee_models import (
    RefereeAuth,
    RefereeError,
    RefereeResources,
    ResourceId,
)
from pkddz.store import (
    JsonObject,
    LlmCall,
    LlmCallQuery,
    read_game,
    read_llm_call_page,
    showmatch,
)

# 分离 journal seq 与 SQL ID；出牌仅在叫抢结束后开始，两者均保持追加游标。
PLAY_OFFSET = 1 << 40


class LogQuery(BaseModel):
    """与冻结 wire 无关的只读过滤。"""

    seat: Annotated[int, Field(ge=0, le=2)] | None = None
    phase: Literal["bid", "play"] | None = None
    only_errors: bool = False
    after_id: Annotated[int, Field(ge=0, le=(1 << 53) - 1)] = 0
    limit: Annotated[int, Field(ge=1, le=500)] = 200


def _matches(entry: JsonObject, query: LogQuery) -> bool:
    return (
        (query.seat is None or entry["seat"] == query.seat)
        and (query.phase is None or entry["phase"] == query.phase)
        and (not query.only_errors or entry["error"] is not None)
        and int(str(entry["id"])) > query.after_id
    )


class AgentLogs:
    """固定可信资源；数据库 mode=ro，不调用迁移或打开运行时。"""

    def __init__(self, resources: RefereeResources, auth: RefereeAuth) -> None:
        """仅保存可信路径和注入的脱敏秘密。"""
        self.resources = resources
        self.secrets = (auth.token, *auth.secrets)

    def read(self, game_id: str, query: LogQuery) -> JsonObject:
        """按追加 ID 翻页，页内按原始 UTC 时刻排列。"""
        require_id(game_id)
        journal = self._journal(game_id)
        entries = self._bids(journal, query)
        entries.extend(self._plays(game_id, journal, query))
        selected = sorted(entries, key=lambda row: int(str(row["id"])))
        page = selected[: query.limit]
        cursor = query.after_id
        if page:
            cursor = max(int(str(row["id"])) for row in page)
        ordered = sorted(
            page,
            key=lambda row: (
                datetime.fromisoformat(str(row["ts"])),
                int(str(row["id"])),
            ),
        )
        return {
            "items": [present(row, self.secrets) for row in ordered],
            "next_after_id": cursor,
            "has_more": len(selected) > query.limit,
        }

    def _journal(self, game_id: str) -> showmatch.Journal | None:
        directory = self.resources.agent_journals
        if directory is None or not game_id.startswith("showmatch-"):
            return None
        try:
            journal = showmatch.read_showmatch_journal(directory / (game_id + ".json"))
        except FileNotFoundError:
            raise RefereeError(404, "Game not found") from None
        if journal.records[0].game_id != game_id:
            raise RefereeError(503, "Invalid journal identity")
        payload = object_value(showmatch.thaw_json(journal.records[0].payload))
        if bid_events.Header.model_validate(payload.get("header")).game_id != game_id:
            raise RefereeError(503, "Invalid journal identity")
        return journal

    def _bids(
        self, journal: showmatch.Journal | None, query: LogQuery
    ) -> list[JsonObject]:
        if journal is None or query.phase == "play" or query.after_id >= PLAY_OFFSET:
            return []
        payload = object_value(showmatch.thaw_json(journal.records[0].payload))
        header = bid_events.Header.model_validate(payload["header"])
        entries: list[JsonObject] = []
        for record in journal.records:
            if record.seq + 1 <= query.after_id:
                continue
            entry = _bid_entry(record, header.roster)
            if entry is not None and _matches(entry, query):
                entries.append(entry)
            if len(entries) > query.limit:
                break
        return entries

    def _plays(
        self, game_id: str, journal: showmatch.Journal | None, query: LogQuery
    ) -> list[JsonObject]:
        with closing(
            sqlite3.connect(
                f"{self.resources.database.absolute().as_uri()}?mode=ro", uri=True
            )
        ) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA query_only = ON")
            connection.execute("BEGIN")
            if read_game(connection, game_id) is None and journal is None:
                raise RefereeError(404, "Game not found")
            if query.phase == "bid":
                return []
            seat, mapping = _play_seat(journal, query.seat)
            if not mapping:
                return []
            calls = read_llm_call_page(
                connection,
                game_id,
                LlmCallQuery(
                    after_id=max(0, query.after_id - PLAY_OFFSET),
                    limit=query.limit + 1,
                    seat=seat,
                    only_errors=query.only_errors,
                    models_only=True,
                ),
            )
        return [_play_entry(call, mapping) for call in calls]


def _play_seat(
    journal: showmatch.Journal | None, seat: int | None
) -> tuple[int | None, tuple[int, ...]]:
    mapping: tuple[int, ...] = (0, 1, 2)
    if journal is not None:
        locked = next(
            (
                record
                for record in journal.records
                if record.type == "BidLandlordLocked"
            ),
            None,
        )
        if locked is None:
            return None, ()
        payload = bid_events.Locked.model_validate(showmatch.thaw_json(locked.payload))
        mapping = tuple(payload.engine_to_physical)
    engine_seat = None
    if seat is not None:
        engine_seat = mapping.index(seat)
    return engine_seat, mapping


def _play_entry(call: LlmCall, mapping: tuple[int, ...]) -> JsonObject:
    identifier = call.id or 0
    entry = call_entry(call, PLAY_OFFSET + identifier, identifier, "play")
    entry["seat"] = mapping[call.seat]
    entry["physical_seat"] = mapping[call.seat]
    entry["engine_seat"] = call.seat
    return entry


def _bid_entry(
    record: showmatch.Record, roster: tuple[bid_events.RosterSeat, ...]
) -> JsonObject | None:
    if record.type not in {"BidCallAudited", "BidRequestStarted", "BidToolCalled"}:
        return None
    payload = object_value(showmatch.thaw_json(record.payload))
    if record.type == "BidCallAudited":
        return call_entry(
            LlmCall.model_validate(payload["call"]), record.seq + 1, record.seq, "bid"
        )
    seat = int(str(payload["physical_seat"]))
    actor = roster[seat]
    if actor.actor_kind != "model":
        return None
    entry: JsonObject = {
        "id": record.seq + 1,
        "seq": record.seq,
        "phase": "bid",
        "kind": record.type,
        "turn_id": payload["decision_id"],
        "seat": seat,
        "agent_id": actor.participant_id,
        "model_id": payload.get("model_id", actor.model_id),
        "ts": record.ts,
        "latency_ms": payload.get("ms"),
        "input_tokens": None,
        "output_tokens": None,
        "cost_usd": None,
        "request": payload,
        "response": None,
        "error": None,
    }
    if record.type == "BidToolCalled":
        entry["response"] = {
            "tool_calls": [{"name": payload["tool"], "arguments": payload["args"]}],
            "result": payload["response"],
        }
        if payload.get("ok") is False:
            entry["error"] = {"message": "工具调用失败", "result": payload["response"]}
    return entry


def create_agent_logs_router(
    resources: RefereeResources, auth: RefereeAuth
) -> APIRouter:
    """复用导演台裁判认证，无公开旁路或额外凭证发行。"""
    logs = AgentLogs(resources, auth)
    router = APIRouter(
        prefix="/referee", dependencies=[Depends(RefereeAuthenticator(auth).require)]
    )

    def read(
        request: Request,
        game_id: ResourceId,
        query: Annotated[LogQuery, Query()],
    ) -> JSONResponse:
        for name in ("seat", "phase", "only_errors", "after_id", "limit"):
            if len(request.query_params.getlist(name)) > 1:
                raise RefereeError(422, "Duplicate query parameter")
        result = logs.read(game_id, query)
        return JSONResponse(result, headers={"Cache-Control": "no-store"})

    router.add_api_route("/games/{game_id}/llm-calls", read, methods=["GET"])
    return router
