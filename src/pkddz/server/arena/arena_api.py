"""Arena 同源 loopback HTTP 边界；只在显式 opt-in 后挂载。"""

import secrets
from decimal import Decimal, InvalidOperation
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, StrictInt, StrictStr
from starlette.responses import JSONResponse

from pkddz.server.arena.arena_config import DEFAULT_PLAYERS, Players
from pkddz.server.arena.arena_session import ArenaSession
from pkddz.server.budget.arena_budget import ArenaBudgetUpdate
from pkddz.server.budget.arena_cost import ArenaBudgetError
from pkddz.server.director.referee_models import RefereeError
from pkddz.server.http.local_api import LocalApiBoundary, read_document
from pkddz.server.providers.roster_admission import _SpendingUnavailableError
from pkddz.server.roles.seat_roles import Roles, public_options
from pkddz.store import JsonObject


class ArenaCreate(BaseModel):
    """Strict classic creation, with optional physical-seat performance choices."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    players: Players = DEFAULT_PLAYERS
    roles: Roles | None = None
    seed: StrictInt | None = None
    cost_cap_usd: StrictStr | None = None


class ArenaApi:
    """所有读写均限定本机与可信 Host；写入另要求同源 JSON 自定义头。"""

    def __init__(self, session: ArenaSession, port: int) -> None:
        """服务端监听端口由可信清单注入，不能从请求任意扩展。"""
        self.session = session
        self.port = port

    async def guard(self, request: Request) -> None:
        """委托原样抽出的共享本机/同源门。"""
        await LocalApiBoundary(self.port).guard(request)

    async def status(self) -> JSONResponse:
        """返回公开状态，绝不返回 key、原始 SDK 错误或配置路径。"""
        return JSONResponse(self.session.status())

    async def role_options(self) -> JSONResponse:
        """Expose only the approved local performance catalog."""
        return JSONResponse(public_options())

    async def create(self, request: Request) -> JSONResponse:
        """客户端可降低单局 cap，不能改变模型、价格、总预算或资源路径。"""
        try:
            body = ArenaCreate.model_validate(await _document(request))
            cap = self.session.config.game_cap_usd
            if body.cost_cap_usd is not None:
                cap = Decimal(body.cost_cap_usd)
            if not cap.is_finite() or cap <= 0:
                raise ValueError("Invalid Arena cap")
            if (
                self.session.ledger.limit_enabled
                and cap > self.session.config.game_cap_usd
            ):
                raise ValueError("Invalid Arena cap")
        except (ValueError, InvalidOperation):
            raise RefereeError(422, "Invalid Arena request") from None
        seed = body.seed
        if seed is None:
            seed = secrets.randbits(64)
        try:
            result = await self.session.create(
                body.players, seed, cap, roles=body.roles
            )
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

    async def reconcile(self, request: Request) -> JSONResponse:
        """显式空 JSON 写操作；保守计入未知预留，不重置任何费用上限。"""
        if await _document(request) != {}:
            raise RefereeError(422, "Invalid Arena request")
        try:
            return JSONResponse(await self.session.reconcile_conservative())
        except ArenaBudgetError:
            raise RefereeError(503, "Arena spending unavailable") from None

    async def budget(self, request: Request) -> JSONResponse:
        """同源显式写入共享预算；非法金额与低于已承诺费用均返回422。"""
        try:
            budget = ArenaBudgetUpdate.model_validate(await _document(request))
            async with self.session.lock:
                self.session.status()
                self.session.ledger.update_budget(budget)
                return JSONResponse(self.session.status())
        except ValueError:
            message = "预算无效：请检查金额、上下限及已支出预留"
            raise RefereeError(422, message) from None
        except ArenaBudgetError:
            raise RefereeError(503, "Arena spending unavailable") from None


def create_arena_router(session: ArenaSession, port: int) -> APIRouter:
    """创建实例隔离的 Arena 路由；普通 serve 不调用此工厂。"""
    api = ArenaApi(session, port)
    router = APIRouter(prefix="/api/arena", dependencies=[Depends(api.guard)])
    router.add_api_route("/role-options", api.role_options, methods=["GET"])
    router.add_api_route("/status", api.status, methods=["GET"])
    router.add_api_route("/games", api.create, methods=["POST"])
    router.add_api_route("/reconcile", api.reconcile, methods=["POST"])
    router.add_api_route("/budget", api.budget, methods=["POST"])
    router.add_api_route("/games/{game_id}/{action}", api.control, methods=["POST"])
    router.add_api_route("/games/{game_id}/live", api.live, methods=["GET"])
    return router


async def _document(request: Request) -> JsonObject:
    return await read_document(request)
