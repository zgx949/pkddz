"""server 层玩家两路由及精确 /mcp 接线；身份/执行只委托 agents 边界。"""

import json

from fastapi import APIRouter, Request
from mcp import types
from starlette.responses import JSONResponse
from starlette.routing import Route

from pkddz.agents import mcp_server

__all__ = ["create_player_router"]


class PlayerApi:
    """玩家 HTTP 薄适配器；不用 FastAPI/Pydantic 提前验证工具参数。"""

    def __init__(self, mcp: mcp_server.McpServer) -> None:
        """绑定与 /mcp 相同的认证/Schema/可信运行时。"""
        self.mcp = mcp

    async def tools(self, request: Request) -> JSONResponse:
        """GET /player/tools：认证后返回与 MCP tools/list 相同的五工具。"""
        try:
            self.mcp.access.authenticate(mcp_server.authorization(request))
            tools = self.mcp.tools()
        except mcp_server.PlayerAccessError as error:
            return mcp_server.error_response(error)
        return JSONResponse({"tools": [_tool_json(tool) for tool in tools]})

    async def call(self, tool_name: str, request: Request) -> JSONResponse:
        """POST 原工具参数；当前本人 schema 失败须由 T17 先记事实和计费。"""
        try:
            self.mcp.access.authenticate(mcp_server.authorization(request))
        except mcp_server.PlayerAccessError as error:
            return mcp_server.error_response(error)
        arguments = await _arguments(request)
        if arguments is None:
            return JSONResponse({"detail": "Invalid request"}, status_code=400)
        try:
            result = await self.mcp.access.call(
                mcp_server.authorization(request), tool_name, arguments
            )
        except mcp_server.PlayerAccessError as error:
            return mcp_server.error_response(error)
        return JSONResponse(result)


async def _arguments(request: Request) -> dict[str, object] | None:
    try:
        value = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    if not isinstance(value, dict):
        return None
    return value


def _tool_json(tool: types.Tool) -> dict[str, object]:
    return tool.model_dump(mode="json", by_alias=True, exclude_none=True)


def create_player_router(mcp: mcp_server.McpServer) -> APIRouter:
    """注入 T24 player_router；精确 /mcp 路由避免 Mount 强制尾斜线重定向。"""
    api = PlayerApi(mcp)
    router = APIRouter()
    router.add_api_route("/player/tools", api.tools, methods=["GET"])
    router.add_api_route("/player/tools/{tool_name}", api.call, methods=["POST"])
    # T24 原工厂还挂载同一 ASGIApp 到 /mcp，供尾斜线路径；绝不二次挂 /mcp。
    router.routes.append(Route("/mcp", mcp, methods=["GET", "POST", "DELETE"]))
    return router
