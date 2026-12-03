"""T24 可注入 FastAPI 工厂；T22 玩家 router 与 /mcp 由组装者提供。"""

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from starlette.responses import JSONResponse
from starlette.status import HTTP_401_UNAUTHORIZED, HTTP_503_SERVICE_UNAVAILABLE
from starlette.types import ASGIApp, Lifespan

from pkddz.engine import FoldError, GameBoundaryError, ObservationError
from pkddz.server.audit.agent_logs import create_agent_logs_router
from pkddz.server.director.referee_api import RefereeApi, create_referee_router
from pkddz.server.director.referee_auth import RefereeAuthenticator
from pkddz.server.director.referee_events import EventSource
from pkddz.server.director.referee_models import (
    LocalResources,
    OverrideUncertainError,
    RefereeAuth,
    RefereeError,
    RefereeResources,
)
from pkddz.server.director.referee_store import game_state, game_states
from pkddz.server.http.ws import SyncHandshake, SyncHub, create_sync_router
from pkddz.store import StoreError

_ERROR_TEXT = {
    401: "Referee authentication required",
    403: "Forbidden",
    404: "Resource not found",
    409: "Resource conflict",
    422: "Invalid request",
    503: "Resource unavailable",
}


@dataclass(frozen=True)
class ServerConfig:
    """已加载 .env 凭证与可信资源；工厂本身不隐式读环境/启动供应商。"""

    auth: RefereeAuth
    referee: RefereeResources
    local: LocalResources


@dataclass(frozen=True)
class AppExtensions:
    """T22 注入位；不导入不存在模块，MCP 生命周期可通过 lifespan 组合。"""

    player_router: APIRouter | None = None
    mcp: ASGIApp | None = None
    lifespan: Lifespan[FastAPI] | None = None
    on_hub: Callable[[SyncHub], None] | None = None


async def _domain_error(request: Request, error: Exception) -> JSONResponse:
    del request
    if not isinstance(error, RefereeError):
        return JSONResponse({"detail": "Resource unavailable"}, status_code=503)
    if isinstance(error, OverrideUncertainError):
        return JSONResponse(
            {"detail": "Override publication outcome uncertain"}, status_code=503
        )
    headers = None
    if error.status == HTTP_401_UNAUTHORIZED:
        headers = {"WWW-Authenticate": "Bearer"}
    status = error.status
    if status not in _ERROR_TEXT:
        status = HTTP_503_SERVICE_UNAVAILABLE
    return JSONResponse(
        {"detail": _ERROR_TEXT[status]}, status_code=status, headers=headers
    )


async def _invalid_request(request: Request, error: Exception) -> JSONResponse:
    del request, error
    # FastAPI 默认验证响应含 input，可能回显恶意注入的 secret；只给静态错误。
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


async def _invalid_state(request: Request, error: Exception) -> JSONResponse:
    del request, error
    return JSONResponse({"detail": "Game state conflict"}, status_code=409)


def create_app(
    config: ServerConfig, extensions: AppExtensions | None = None
) -> FastAPI:
    """组装裁判/媒体/WS 与可选玩家/MCP；返回独立 app，绝无全局可变状态。"""
    if extensions is None:
        extensions = AppExtensions()
    app = FastAPI(lifespan=extensions.lifespan)
    authenticator = RefereeAuthenticator(config.auth)
    source = EventSource(
        partial(game_state, config.referee.database),
        partial(game_states, config.referee.database),
    )
    hub = SyncHub((config.auth.token, *config.auth.secrets), source)
    app.state.sync_hub = hub
    api = RefereeApi(config.referee, config.local, config.auth, hub)
    app.include_router(create_referee_router(api, authenticator))
    app.include_router(create_agent_logs_router(config.referee, config.auth))
    app.add_api_route("/media/audio/{audio_hash}.wav", api.audio, methods=["GET"])
    app.add_api_route(
        "/media/audio/{audio_hash}.env.json", api.envelope, methods=["GET"]
    )
    app.include_router(create_sync_router(hub, SyncHandshake(authenticator).resolve))
    if extensions.player_router is not None:
        app.include_router(extensions.player_router)
    if extensions.mcp is not None:
        app.mount("/mcp", extensions.mcp)
    _error_handlers(app)
    if extensions.on_hub is not None:
        extensions.on_hub(hub)
    return app


def _error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(RefereeError, _domain_error)
    app.add_exception_handler(RequestValidationError, _invalid_request)
    app.add_exception_handler(GameBoundaryError, _invalid_state)
    for error in (
        sqlite3.Error,
        OSError,
        StoreError,
        FoldError,
        ObservationError,
        ValidationError,
    ):
        app.add_exception_handler(error, _domain_error)
