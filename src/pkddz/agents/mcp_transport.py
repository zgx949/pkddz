"""MCP 实例传输安全边界：标准错误摘要和无原 header 的安全预拒绝。"""

import json
import logging

from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import Message, Receive, Scope, Send

_LOGGER = logging.getLogger(__name__)
_ERROR_MESSAGES = {
    -32700: "Parse error",
    -32600: "Invalid request",
    -32601: "Method not found",
    -32602: "Invalid request parameters",
    -32603: "Internal error",
}
_SAFE_MESSAGES = frozenset(
    (*_ERROR_MESSAGES.values(), "Resource unavailable", "Invalid tool arguments")
)
_HTTP_MISDIRECTED = 421
_HTTP_FORBIDDEN = 403


def reject_headers(
    request: Request, settings: TransportSecuritySettings
) -> Response | None:
    """按 SDK 同一清单预拒绝，保留400优先级及421/403，不让原 header 进日志。"""
    content_type = request.headers.get("content-type", "").lower()
    if request.method == "POST" and not content_type.startswith("application/json"):
        return None
    if not _matches(request.headers.get("host"), settings.allowed_hosts):
        _LOGGER.warning("Rejected MCP Host header")
        return Response("Invalid Host header", status_code=_HTTP_MISDIRECTED)
    origin = request.headers.get("origin")
    if origin and not _matches(origin, settings.allowed_origins):
        _LOGGER.warning("Rejected MCP Origin header")
        return Response("Invalid Origin header", status_code=_HTTP_FORBIDDEN)
    return None


def _matches(value: str | None, allowed: list[str]) -> bool:
    if not value:
        return False
    return value in allowed or any(_port_match(value, item) for item in allowed)


def _port_match(value: str, pattern: str) -> bool:
    # 与锁定 SDK 的 :* 匹配相同；合法请求仍交给开启防护的 SDK 再次检查。
    return pattern.endswith(":*") and value.startswith(pattern[:-1])


def _safe_json(body: bytes) -> bytes:
    try:
        value: object = json.loads(body)
    except (ValueError, UnicodeDecodeError, RecursionError):
        return body
    if not isinstance(value, dict) or "result" in value:
        return body
    error = _error(value)
    if error is None:
        return body
    # 不改关联 id、协议元数据或成功 result；错误 data/原异常图不出公开边界。
    value["error"] = error
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


def _error(value: dict[str, object]) -> dict[str, object] | None:
    error = value.get("error")
    if value.get("jsonrpc") != "2.0" or not isinstance(error, dict):
        return None
    code = error.get("code")
    if not isinstance(code, int):
        return None
    message = _ERROR_MESSAGES.get(code, "Request rejected")
    original = error.get("message")
    if isinstance(original, str) and original in _SAFE_MESSAGES:
        message = original
    return {"code": code, "message": message}


def _safe_event(event: bytes) -> bytes:
    lines = event.splitlines(keepends=True)
    data = b"\n".join(_data(line) for line in lines if line.startswith(b"data:"))
    safe = _safe_json(data)
    if safe == data:
        return event
    return _replace_data(lines, safe)


def _data(line: bytes) -> bytes:
    value = line.rstrip(b"\r\n")[len(b"data:") :]
    if value.startswith(b" "):
        return value[1:]
    return value


def _replace_data(lines: list[bytes], safe: bytes) -> bytes:
    replaced = False
    output = []
    for line in lines:
        if not line.startswith(b"data:"):
            output.append(line)
        elif not replaced:
            ending = b"\n"
            if line.endswith(b"\r\n"):
                ending = b"\r\n"
            output.append(b"data: " + safe + ending)
            replaced = True
    return b"".join(output)


def _event_end(buffer: bytes) -> int:
    positions = (buffer.find(b"\n\n"), buffer.find(b"\r\n\r\n"))
    endings = [position for position in positions if position >= 0]
    if not endings:
        return 0
    position = min(endings)
    if buffer[position : position + len(b"\r\n")] == b"\r\n":
        return position + len(b"\r\n\r\n")
    return position + len(b"\n\n")


def _headers(start: Message, length: int | None) -> Message:
    headers = [
        item for item in start["headers"] if item[0].lower() != b"content-length"
    ]
    if length is not None:
        headers.append((b"content-length", str(length).encode()))
    return {**start, "headers": headers}


class SafeMcpSend:
    """每请求独立 ASGI send 适配器；JSON 完整拼接，SSE 按事件增量输出。"""

    def __init__(self, send: Send) -> None:
        """只持有当前响应，既不缓存凭证，也不改 SDK/进程日志配置。"""
        self._send = send
        self._start: Message = {}
        self._kind = "other"
        self._buffer = b""
        self._started = False

    async def __call__(self, message: Message) -> None:
        """只安全化 JSON-RPC error，成功结果逐字保留；取消由原调用链传播。"""
        if message["type"] == "http.response.start":
            await self._begin(message)
            return
        if message["type"] != "http.response.body" or self._kind == "other":
            await self._send(message)
            return
        self._buffer += message.get("body", b"")
        if self._kind == "sse":
            await self._stream(message)
        elif not message.get("more_body", False):
            await self._json(message)

    async def _begin(self, message: Message) -> None:
        self._start = message
        content_type = dict(message["headers"]).get(b"content-type", b"").lower()
        if content_type.startswith(b"application/json"):
            self._kind = "json"
            return
        if content_type.startswith(b"text/event-stream"):
            self._kind = "sse"
            message = _headers(message, None)
        await self._send_start(message)

    async def _json(self, message: Message) -> None:
        safe = _safe_json(self._buffer)
        start = self._start
        if safe != self._buffer:
            start = _headers(start, len(safe))
        await self._send_start(start)
        await self._send({**message, "body": safe})
        self._buffer = b""

    async def _stream(self, message: Message) -> None:
        end = _event_end(self._buffer)
        while end:
            event, self._buffer = self._buffer[:end], self._buffer[end:]
            await self._send(
                {
                    "type": "http.response.body",
                    "body": _safe_event(event),
                    "more_body": True,
                }
            )
            end = _event_end(self._buffer)
        if not message.get("more_body", False):
            # SSE 规范丢弃 EOF 前未被空行结束的事件；不能输出未校验的残片。
            self._buffer = b""
            await self._send({**message, "body": b""})

    async def _send_start(self, message: Message) -> None:
        self._started = True
        await self._send(message)

    async def failed(self, scope: Scope, receive: Receive) -> None:
        """未知传输异常只记固定诊断；未开始时503，已开始则有界结束响应。"""
        _LOGGER.error("MCP transport failed")
        self._buffer = b""
        if self._started:
            await self._send(
                {"type": "http.response.body", "body": b"", "more_body": False}
            )
            return
        await JSONResponse({"detail": "Resource unavailable"}, status_code=503)(
            scope, receive, self._send
        )
