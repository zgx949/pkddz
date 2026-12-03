"""同源本机供应商配置接口；独立于冻结 wire 和前端生成类型。"""

from fastapi import APIRouter, Depends, Request
from starlette.responses import JSONResponse

from pkddz.server.arena.arena_session import ArenaSession
from pkddz.server.director.referee_models import RefereeError
from pkddz.server.http.local_api import LocalApiBoundary, read_document
from pkddz.server.providers.provider_models import ProviderUpdates


class ProviderApi:
    """仅持当前服务的可信实例，不将请求字段作为文件路径。"""

    def __init__(self, session: ArenaSession) -> None:
        """不创建 SDK、不发送模型请求。"""
        self.session = session

    async def read(self) -> JSONResponse:
        """当前实际值白名单投影。"""
        return JSONResponse(
            self.session.provider_settings.public(),
            headers={"Cache-Control": "no-store"},
        )

    async def update(self, request: Request) -> JSONResponse:
        """同共享建局锁原子更新；当前对局持有独立不可变快照。"""
        try:
            updates = ProviderUpdates.model_validate(await read_document(request))
        except ValueError:
            raise RefereeError(
                422, "供应商配置无效：请检查模型、地址和凭据格式"
            ) from None
        async with self.session.lock:
            try:
                self.session.provider_settings.update(updates)
            except (OSError, ValueError):
                raise RefereeError(503, "供应商配置保存失败") from None
            self.session.configured_players[:] = (
                self.session.provider_settings.available()
            )
            self.session.configured = (
                self.session.provider_settings.current["deepseek"].api_key is not None
            )
        return await self.read()


def create_provider_router(session: ArenaSession, port: int) -> APIRouter:
    """四家配置的 GET/POST 均强制回环及同源读取门。"""
    router = APIRouter(
        prefix="/api/arena", dependencies=[Depends(LocalApiBoundary(port).private_read)]
    )
    api = ProviderApi(session)
    router.add_api_route("/providers", api.read, methods=["GET"])
    router.add_api_route("/providers", api.update, methods=["POST"])
    return router
