"""T24 WS 生命周期与有序广播；Q019 握手身份与 Q020 消息权限。"""

import asyncio
import hmac
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError
from starlette.responses import JSONResponse

from pkddz.engine import Event, GameState
from pkddz.server.director.referee_auth import (
    RefereeAuthenticator,
    bearer,
    check_origin,
    local_peer,
)
from pkddz.server.director.referee_events import EventJournal, EventSource
from pkddz.server.director.referee_models import RefereeError
from pkddz.server.http.ws_models import DIRECTOR_MESSAGE, decode_message
from pkddz.server.http.ws_transport import SocketSender
from pkddz.store import JsonObject, redact

_PROTOCOL = "pkddz-sync.v1"
_AUTH_PREFIX = "pkddz-auth."
_MAX_MESSAGE = 16384
_LOGGER = logging.getLogger(__name__)


class Role(StrEnum):
    """可信握手确定的只读舞台或导演身份。"""

    DIRECTOR = "director"
    STAGE = "stage"


@dataclass(frozen=True)
class SyncIdentity:
    """可信 resolver 返回的连接角色与唯一可回显子协议。"""

    role: Role
    subprotocol: str | None = None


type IdentityResolver = Callable[[WebSocket], Awaitable[SyncIdentity]]


class SyncHandshake:
    """Q019 唯一外部握手；不创造认证上行消息或 URL token。"""

    def __init__(self, authenticator: RefereeAuthenticator) -> None:
        """复用 HTTP 独立裁判摘要比较器。"""
        self._authenticator = authenticator

    async def resolve(self, socket: WebSocket) -> SyncIdentity:
        """验证角色、来源及双凭证一致性；失败抛静态 RefereeError。"""
        roles = socket.query_params.getlist("role")
        if len(roles) != 1 or roles[0] not in Role:
            raise RefereeError(400, "Invalid sync role")
        if set(socket.query_params) != {"role"}:
            raise RefereeError(400, "Unexpected sync query")
        check_origin(socket)
        role = Role(roles[0])
        protocol, token = _credentials(socket)
        if role == Role.DIRECTOR and not self._authenticator.matches(token):
            raise RefereeError(401, "Referee authentication required")
        if role == Role.STAGE:
            _require_local_stage(socket)
        return SyncIdentity(role, protocol)


def _credentials(socket: WebSocket) -> tuple[str | None, str | None]:
    protocols = list(socket.scope.get("subprotocols", []))
    auth_protocols = [value for value in protocols if value.startswith(_AUTH_PREFIX)]
    if len(auth_protocols) > 1 or len(protocols) != len(set(protocols)):
        raise RefereeError(401, "Invalid sync credentials")
    authorization = socket.headers.getlist("authorization")
    if len(authorization) > 1:
        raise RefereeError(401, "Invalid sync credentials")
    token = None
    if authorization:
        token = bearer(authorization[0])
    if auth_protocols:
        browser_token = auth_protocols[0][len(_AUTH_PREFIX) :]
        if _PROTOCOL not in protocols:
            raise RefereeError(401, "Invalid sync credentials")
        if authorization and not hmac.compare_digest(
            (token or "").encode(), browser_token.encode()
        ):
            raise RefereeError(401, "Invalid sync credentials")
        token = browser_token
    protocol = None
    if _PROTOCOL in protocols:
        protocol = _PROTOCOL
    return protocol, token


def _require_local_stage(socket: WebSocket) -> None:
    if socket.client is None or not local_peer(socket.client.host):
        raise RefereeError(403, "Stage requires loopback")


class SyncHub:
    """单 app 有序扇出；可变成员只管理连接生命周期，不保存比赛事实。"""

    def __init__(
        self, secrets: tuple[str, ...] = (), source: EventSource | None = None
    ) -> None:
        """共享发送锁保证多个导演并发发送时所有舞台接收顺序相同。"""
        self._clients: dict[WebSocket, Role] = {}
        self._lock = asyncio.Lock()
        self._secrets = secrets
        self._journal = EventJournal(source)
        self._sender = SocketSender()
        self._publishing: set[asyncio.Task[None]] = set()

    @property
    def connection_count(self) -> int:
        """返回当前活跃成员数量，便于生命周期监控。"""
        return len(self._clients)

    async def join(self, socket: WebSocket, identity: SyncIdentity) -> None:
        """完成握手并登记；凭证子协议永不回显。"""
        async with self._lock:
            if identity.role == Role.DIRECTOR:
                self._journal.anchor()
            await socket.accept(subprotocol=identity.subprotocol)
            self._clients[socket] = identity.role

    async def leave(self, socket: WebSocket) -> None:
        """幂等清理断连，避免泄漏已失效舞台或导演。"""
        async with self._lock:
            self._clients.pop(socket, None)

    async def broadcast(self, message: JsonObject) -> None:
        """已验证的导演控制只发送给舞台；导演不接收控制回声。"""
        await self._publish(message, Role.STAGE)

    async def publish_event(self, event: Event) -> None:
        """可信引擎在事务提交后调用；全知事件仅发给导演。"""
        task = asyncio.create_task(self._commit_event(event))
        await self._await_publication(task)

    async def observe(self, state: GameState) -> None:
        """控制执行前登记可信历史起点，不持锁调用外部控制器。"""
        async with self._lock:
            self._journal.observe(state)

    async def publish_committed(self, state: GameState) -> None:
        """HTTP 与外部事件 hook 共用逐局完整前缀游标。"""
        task = asyncio.create_task(self._commit_state(state))
        await self._await_publication(task)

    async def _await_publication(self, task: asyncio.Task[None]) -> None:
        self._publishing.add(task)
        task.add_done_callback(self._publication_done)
        # 请求取消不能截断已经开始的 fanout，导致重试重复或漏掉健康成员。
        await asyncio.shield(task)

    def _publication_done(self, task: asyncio.Task[None]) -> None:
        self._publishing.discard(task)
        if not task.cancelled() and task.exception() is not None:
            _LOGGER.error("Committed event publication failed")

    async def _commit_event(self, event: Event) -> None:
        async with self._lock:
            prefix = self._journal.committed(event)
            await self._emit_events(self._journal.suffix(prefix))

    async def _commit_state(self, state: GameState) -> None:
        async with self._lock:
            await self._emit_events(self._journal.pending(state))

    async def _emit_events(self, events: tuple[Event, ...]) -> None:
        for event in events:
            message: JsonObject = {
                "type": "event",
                "game_id": event.game_id,
                "event": event.model_dump(mode="json"),
            }
            await self._fanout(message, Role.DIRECTOR)
            self._journal.record(event)

    async def _publish(self, message: JsonObject, role: Role) -> None:
        async with self._lock:
            await self._fanout(message, role)

    async def _fanout(self, message: JsonObject, role: Role) -> None:
        clean = redact(message, secrets=self._secrets)
        recipients = [
            socket for socket, value in self._clients.items() if value == role
        ]
        for socket in recipients:
            if not await self._sender.send(socket, clean):
                self._clients.pop(socket, None)


async def _receive(socket: WebSocket, identity: SyncIdentity, hub: SyncHub) -> bool:
    frame = await socket.receive()
    if frame["type"] == "websocket.disconnect":
        return False
    if identity.role == Role.STAGE:
        await socket.close(code=1008)
        return False
    return await _receive_director(socket, frame.get("text"), hub)


async def _receive_director(socket: WebSocket, raw: str | None, hub: SyncHub) -> bool:
    if raw is None or len(raw) > _MAX_MESSAGE:
        await socket.close(code=1003)
        return False
    try:
        decoded = decode_message(raw)
    except (ValueError, RecursionError):
        await socket.close(code=1003)
        return False
    return await _validate_broadcast(socket, decoded, hub)


async def _validate_broadcast(socket: WebSocket, decoded: object, hub: SyncHub) -> bool:
    try:
        message = DIRECTOR_MESSAGE.validate_python(decoded)
    except ValidationError:
        await socket.close(code=1008)
        return False
    await hub.broadcast(message.model_dump(mode="json"))
    return True


def create_sync_router(hub: SyncHub, resolver: IdentityResolver) -> APIRouter:
    """组合可注入身份 resolver 与 hub；外部默认由 Q019 SyncHandshake 提供。"""
    router = APIRouter()

    @router.websocket("/ws/sync")
    async def sync(socket: WebSocket) -> None:
        try:
            identity = await resolver(socket)
        except RefereeError as error:
            await socket.send_denial_response(
                JSONResponse({"detail": str(error)}, status_code=error.status)
            )
            return
        await hub.join(socket, identity)
        try:
            while await _receive(socket, identity, hub):
                continue
        except WebSocketDisconnect:
            return
        finally:
            await hub.leave(socket)

    return router
