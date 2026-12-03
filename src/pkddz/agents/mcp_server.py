"""官方 MCP 2.3 Streamable HTTP：无状态协议，共享 T17 可信玩家运行时。"""

import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import cast

from mcp import MCPError, types
from mcp.server.context import ServerRequestContext
from mcp.server.lowlevel.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import (
    RequestBodyLimitMiddleware,
    TransportSecuritySettings,
)
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.status import HTTP_401_UNAUTHORIZED, HTTP_422_UNPROCESSABLE_CONTENT
from starlette.types import Receive, Scope, Send

from pkddz.agents.mcp.mcp_access import (
    FailureBoundary,
    PlayerAccess,
    PlayerAccessConfig,
    PlayerAccessError,
)
from pkddz.agents.mcp.mcp_transport import SafeMcpInput, SafeMcpSend, reject_headers
from pkddz.agents.tooling.tools import TOOL_DEFINITIONS, ToolDefinition
from pkddz.store import JsonObject

__all__ = [
    "McpServer",
    "PlayerAccess",
    "PlayerAccessConfig",
    "PlayerAccessError",
    "authorization",
    "error_response",
    "parameter_schema",
]

type SchemaProvider = Callable[[ToolDefinition], JsonObject]
_INVALID_PARAMS = -32602
_INTERNAL_ERROR = -32603
_HTTP_MESSAGES = {
    401: "Player authentication required",
    409: "Game state conflict",
    422: "Invalid tool arguments",
    503: "Resource unavailable",
}


def parameter_schema(definition: ToolDefinition) -> JsonObject:
    """窄注入默认值只读 T17 参数模型；T18 最终导出接线由集成者处理。"""
    return cast("JsonObject", definition.parameters.model_json_schema())


def error_response(error: PlayerAccessError) -> JSONResponse:
    """固定 HTTP 摘要，不回传凭证、工具参数或异常原文。"""
    headers = None
    if error.status == HTTP_401_UNAUTHORIZED:
        headers = {"WWW-Authenticate": "Bearer"}
    return JSONResponse(
        {"detail": _HTTP_MESSAGES.get(error.status, "Resource unavailable")},
        status_code=error.status,
        headers=headers,
    )


def authorization(request: Request) -> str | None:
    """拒绝多重认证 header，不接受 query/body/sessionID 身份。"""
    values = request.headers.getlist("authorization")
    if len(values) != 1:
        return None
    return values[0]


class McpServer:
    """每个应用一个 SDK manager；协议 transport 的重建不会刷新游戏账户。"""

    def __init__(
        self,
        access: PlayerAccess,
        *,
        schema: SchemaProvider = parameter_schema,
        security: TransportSecuritySettings | None = None,
    ) -> None:
        """保护 Host/Origin，默认只接受 loopback；生产须显式可信主机清单。"""
        self.access = access
        self.schema = schema
        self.server = Server[object](
            "pkddz-player", on_list_tools=self._list_tools, on_call_tool=self._call_tool
        )
        if security is None:
            security = TransportSecuritySettings(
                allowed_hosts=["127.0.0.1:*", "localhost:*", "127.0.0.1", "localhost"],
                allowed_origins=["http://127.0.0.1:*", "http://localhost:*"],
            )
        if not security.enable_dns_rebinding_protection:
            raise ValueError("MCP transport security is required")
        self._security = security.model_copy(deep=True)
        self.manager = StreamableHTTPSessionManager(
            self.server,
            stateless=True,
            json_response=True,
            security_settings=self._security,
        )
        self._input = RequestBodyLimitMiddleware(
            SafeMcpInput(self.manager), self.manager.max_request_body_size
        )

    def tools(self) -> list[types.Tool]:
        """从唯一参数模型生成 SDK 工具对象；不复制 T18 格式导出实现。"""
        boundary = FailureBoundary()
        with boundary:
            return [self._tool(definition) for definition in TOOL_DEFINITIONS]
        raise PlayerAccessError(503)

    def _tool(self, definition: ToolDefinition) -> types.Tool:
        return types.Tool(
            name=definition.name,
            description=definition.description,
            input_schema=self.schema(definition),
        )

    async def _list_tools(
        self,
        context: ServerRequestContext[object],
        params: types.PaginatedRequestParams | None,
    ) -> types.ListToolsResult:
        del params
        try:
            self.access.authenticate(_authorization(context))
            return types.ListToolsResult(tools=self.tools())
        except PlayerAccessError:
            raise MCPError(
                code=_INTERNAL_ERROR, message="Resource unavailable"
            ) from None

    async def _call_tool(
        self, context: ServerRequestContext[object], params: types.CallToolRequestParams
    ) -> types.CallToolResult:
        try:
            result = await self.access.call(
                _authorization(context), params.name, params.arguments or {}
            )
        except PlayerAccessError as error:
            raise _protocol_error(error) from None
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=json.dumps(result))],
            structured_content=result,
        )

    @asynccontextmanager
    async def lifespan(self, app: Starlette) -> AsyncIterator[None]:
        """交给 T24 AppExtensions 的应用 lifespan；SDK 关闭所有 transport。"""
        del app
        async with self.manager.run():
            yield

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """每个真实 HTTP 请求重验凭证；直接委托官方协议/通知/断连管理。"""
        request = Request(scope, receive)
        if scope.get("path") not in ("/mcp", "/mcp/"):
            await JSONResponse({"detail": "Not found"}, status_code=404)(
                scope, receive, send
            )
            return
        try:
            self.access.authenticate(authorization(request))
        except PlayerAccessError as error:
            await error_response(error)(scope, receive, send)
            return
        rejected = reject_headers(request, self._security)
        if rejected is not None:
            await rejected(scope, receive, send)
            return
        await self._transport(scope, receive, send)

    async def _transport(self, scope: Scope, receive: Receive, send: Send) -> None:
        boundary = FailureBoundary()
        safe_send = SafeMcpSend(send)
        with boundary:
            await self._input(scope, receive, safe_send)
            return
        await safe_send.failed(scope, receive)


def _authorization(context: ServerRequestContext[object]) -> str | None:
    if not isinstance(context.request, Request):
        raise PlayerAccessError(503)
    return authorization(context.request)


def _protocol_error(error: PlayerAccessError) -> MCPError:
    if error.status == HTTP_422_UNPROCESSABLE_CONTENT:
        return MCPError(code=_INVALID_PARAMS, message="Invalid tool arguments")
    return MCPError(code=_INTERNAL_ERROR, message="Resource unavailable")
