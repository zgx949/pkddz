"""server 层showmatch同源loopback路由；没有真人工具或token签发。"""

from decimal import InvalidOperation

from fastapi import APIRouter, Depends, Request
from starlette.responses import JSONResponse

from pkddz.server.director.referee_auth import RefereeAuthenticator
from pkddz.server.director.referee_models import RefereeAuth, RefereeError
from pkddz.server.http.local_api import LocalApiBoundary, read_document
from pkddz.server.showmatch.live.showmatch_session import ShowmatchSession
from pkddz.server.showmatch.showmatch_models import ControlAction, ShowmatchCreate
from pkddz.server.showmatch.showmatch_source import ShowmatchSource


class ShowmatchApi:
    """普通API沿原本机CSRF门；私有archive额外叠裁判认证。"""

    def __init__(self, session: ShowmatchSession, source: ShowmatchSource) -> None:
        """实例资源全部由同服务可信装配方提供。"""
        self.session, self.source = session, source

    async def status(self) -> JSONResponse:
        """无活局时active=null，不构造预算、SDK或引擎。"""
        return JSONResponse(self.session.service_status())

    async def create(self, request: Request) -> JSONResponse:
        """模型/费率/seed/路径和human写入口都不能由请求注入。"""
        try:
            body = ShowmatchCreate.model_validate(await read_document(request))
        except (ValueError, InvalidOperation):
            raise RefereeError(422, "Invalid Showmatch request") from None
        result = await self.session.create(body)
        return JSONResponse(result.model_dump(mode="json"), status_code=201)

    async def control(
        self, game_id: str, action: ControlAction, request: Request
    ) -> JSONResponse:
        """只控制本活体，不自动恢复历史付费或把stop变正式判负。"""
        if await read_document(request) != {}:
            raise RefereeError(422, "Invalid Showmatch request")
        result = await self.session.control(game_id, action)
        return JSONResponse(result.model_dump(mode="json"))

    async def live(self, game_id: str) -> JSONResponse:
        """观众可见三明手，锁前底牌固定null。"""
        result = await self.source.read(game_id)
        return JSONResponse(result.model_dump(mode="json"))

    async def archive(self, game_id: str) -> JSONResponse:
        """此方法只登记在已裁判认证的独立路由。"""
        result = await self.source.archive(game_id)
        return JSONResponse(result.model_dump(mode="json"))


def create_showmatch_router(
    session: ShowmatchSession, source: ShowmatchSource, port: int, auth: RefereeAuth
) -> APIRouter:
    """普通接口不签发player token；archive沿用独立裁判认证。"""
    api = ShowmatchApi(session, source)
    boundary = LocalApiBoundary(port)
    router = APIRouter(prefix="/api/showmatch", dependencies=[Depends(boundary.guard)])
    router.add_api_route("/status", api.status, methods=["GET"])
    router.add_api_route("/games", api.create, methods=["POST"])
    router.add_api_route("/games/{game_id}/{action}", api.control, methods=["POST"])
    router.add_api_route("/games/{game_id}/live", api.live, methods=["GET"])
    router.add_api_route(
        "/games/{game_id}/archive",
        api.archive,
        methods=["GET"],
        dependencies=[Depends(RefereeAuthenticator(auth).require)],
    )
    return router
