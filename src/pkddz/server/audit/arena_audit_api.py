"""免令牌本机只读审计，完全复用裁判日志投影与物理席映射。"""

from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from pydantic import JsonValue
from starlette.responses import JSONResponse

from pkddz.server.audit.agent_log_view import present_games
from pkddz.server.audit.agent_logs import AgentLogs, LogQuery
from pkddz.server.audit.arena_audit_games import recent_games
from pkddz.server.audit.arena_audit_models import AuditCalls, AuditGames
from pkddz.server.director.referee_models import (
    RefereeAuth,
    RefereeError,
    RefereeResources,
    ResourceId,
)
from pkddz.server.http.local_api import LocalApiBoundary


def create_audit_router(
    resources: RefereeResources,
    auth: RefereeAuth,
    port: int,
    secrets: Callable[[], tuple[str, ...]],
) -> APIRouter:
    """仅在 Arena opt-in 服务挂载，私有 GET 同样拒绝跨站。"""
    router = APIRouter(
        prefix="/api/arena/audit",
        dependencies=[Depends(LocalApiBoundary(port).private_read)],
    )

    def logs() -> AgentLogs:
        return AgentLogs(
            resources, RefereeAuth(auth.token, (*auth.secrets, *secrets()))
        )

    def games(
        request: Request, limit: Annotated[int, Query(ge=1, le=50)] = 20
    ) -> JSONResponse:
        _single_query(request, ("limit",))
        reader = logs()
        result = AuditGames.model_validate(recent_games(reader, limit))
        return _response(present_games(result.model_dump(mode="json"), reader.secrets))

    def calls(
        request: Request,
        game_id: ResourceId,
        after_id: Annotated[int, Query(ge=0, le=(1 << 53) - 1)] = 0,
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
    ) -> JSONResponse:
        _single_query(request, ("after_id", "limit"))
        result = AuditCalls.model_validate(
            logs().read(game_id, LogQuery(after_id=after_id, limit=limit))
        )
        return _response(result.model_dump(mode="json"))

    router.add_api_route("/games", games, methods=["GET"])
    router.add_api_route("/games/{game_id}/llm-calls", calls, methods=["GET"])
    return router


def _single_query(request: Request, names: tuple[str, ...]) -> None:
    for name in names:
        if len(request.query_params.getlist(name)) > 1:
            raise RefereeError(422, "Duplicate query parameter")


def _response(value: JsonValue) -> JSONResponse:
    return JSONResponse(value, headers={"Cache-Control": "no-store"})
