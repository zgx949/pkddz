"""Arena 同源 loopback HTTP 边界；只在显式 opt-in 后挂载。"""

import ipaddress
import json
import secrets
from decimal import Decimal, InvalidOperation
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, StrictInt, StrictStr
from starlette.responses import JSONResponse

from pkddz.server.arena_config import DEFAULT_PLAYERS, Players
from pkddz.server.arena_cost import ArenaBudgetError
from pkddz.server.arena_session import ArenaSession, _SpendingUnavailableError
from pkddz.server.referee_models import RefereeError
from pkddz.store import JsonObject

_MAX_BODY = 4096
_HOSTS = ("localhost", "127.0.0.1", "::1")


class _Create(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    players: Players = DEFAULT_PLAYERS
    seed: StrictInt | None = None
    cost_cap_usd: StrictStr | None = None


class ArenaApi:
    """所有读写均限定本机与可信 Host；写入另要求同源 JSON 自定义头。"""

    def __init__(self, session: ArenaSession, port: int) -> None:
        """服务端监听端口由可信清单注入，不能从请求任意扩展。"""
        self.session = session
        self.port = port

    async def guard(self, request: Request) -> None:
        """无 token 消费入口的 CSRF 门；在解析模型输入前拒绝外站写。"""
        if request.client is None:
            raise RefereeError(403, "Arena forbidden")
        try:
            local = ipaddress.ip_address(request.client.host).is_loopback
        except ValueError:
            local = False
        host = _single(request, "host")
        try:
            target = urlsplit("//" + host)
            valid = (
                target.hostname in _HOSTS
                and target.port == self.port
                and not (
                    target.username
                    or target.password
                    or target.path
                    or target.query
                    or target.fragment
                )
            )
        except ValueError:
            valid = False
        if not local or not valid:
            raise RefereeError(403, "Arena forbidden")
        if request.method == "POST":
            _write_guard(request, host)

    async def status(self) -> JSONResponse:
        """返回公开状态，绝不返回 key、原始 SDK 错误或配置路径。"""
        return JSONResponse(self.session.status())

    async def create(self, request: Request) -> JSONResponse:
        """客户端可降低单局 cap，不能改变模型、价格、总预算或资源路径。"""
        try:
            body = _Create.model_validate(await _document(request))
            cap = self.session.config.game_cap_usd
            if body.cost_cap_usd is not None:
                cap = Decimal(body.cost_cap_usd)
            if not cap.is_finite() or not 0 < cap <= self.session.config.game_cap_usd:
                raise ValueError("Invalid Arena cap")
        except (ValueError, InvalidOperation):
            raise RefereeError(422, "Invalid Arena request") from None
        seed = body.seed
        if seed is None:
            seed = secrets.randbits(64)
        try:
            result = await self.session.create(body.players, seed, cap)
        except _SpendingUnavailableError:
            return JSONResponse(
                {"detail": "Arena spending unavailable"}, status_code=503
            )
        except ArenaBudgetError:
            raise RefereeError(503, "Arena spending unavailable") from None
        return JSONResponse(result, status_code=201)

    async def control(
        self, game_id: str, action: Literal["pause", "resume", "stop"], request: Request
    ) -> JSONResponse:
        """复用原 controller 控制；操作者停止不产生 GameForfeited。"""
        if await _document(request) != {}:
            raise RefereeError(422, "Invalid Arena request")
        return JSONResponse(await self.session.control(game_id, action))

    async def live(self, game_id: str) -> JSONResponse:
        """返回原 ShowTimelineSource 编译结果、固定裁判投影和最后事实 seq。"""
        return JSONResponse(await self.session.live(game_id))


def create_arena_router(session: ArenaSession, port: int) -> APIRouter:
    """创建实例隔离的 Arena 路由；普通 serve 不调用此工厂。"""
    api = ArenaApi(session, port)
    router = APIRouter(prefix="/api/arena", dependencies=[Depends(api.guard)])
    router.add_api_route("/status", api.status, methods=["GET"])
    router.add_api_route("/games", api.create, methods=["POST"])
    router.add_api_route("/games/{game_id}/{action}", api.control, methods=["POST"])
    router.add_api_route("/games/{game_id}/live", api.live, methods=["GET"])
    return router


def _single(request: Request, name: str) -> str:
    values = request.headers.getlist(name)
    if len(values) > 1:
        raise RefereeError(403, "Arena forbidden")
    if not values:
        return ""
    return values[0]


def _write_guard(request: Request, host: str) -> None:
    content = _single(request, "content-type").partition(";")[0].strip().lower()
    origin = _single(request, "origin")
    fetch_site = _single(request, "sec-fetch-site")
    if (
        content != "application/json"
        or _single(request, "x-arena-request") != "1"
        or fetch_site not in ("", "same-origin", "none")
        or (origin and origin != request.url.scheme + "://" + host)
    ):
        raise RefereeError(403, "Arena forbidden")


async def _document(request: Request) -> JsonObject:
    try:
        raw = await request.body()
        if len(raw) > _MAX_BODY:
            raise ValueError("Arena body too large")
        value = json.loads(raw, object_pairs_hook=_pairs)
        if not isinstance(value, dict):
            raise ValueError("Arena object required")
        return value
    except (ValueError, UnicodeError):
        raise RefereeError(422, "Invalid Arena request") from None


def _pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("Duplicate Arena request key")
        result[name] = value
    return result
