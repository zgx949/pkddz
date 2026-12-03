"""agents 外部玩家边界：实时凭证、可信运行时钉扎及脱敏 dispatch。"""

import hashlib
import secrets
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from types import TracebackType

from pkddz.agents.tooling.tool_input import arguments as tool_arguments
from pkddz.agents.tooling.tools import PlayerSession, PlayerTools, ToolInputError
from pkddz.engine import GameBoundaryError, GameStatus, Seat
from pkddz.store import JsonObject, credentials

type RuntimeProvider = Callable[[str, Seat], PlayerSession]
type UtcClock = Callable[[], datetime]
_TERMINAL = frozenset((GameStatus.FINISHED, GameStatus.FORFEITED))
_TOKEN_BYTES = 32
_BEARER_PARTS = 2


class PlayerAccessError(RuntimeError):
    """仅携带固定安全状态；HTTP 和 MCP 只映射状态，不返回原始异常。"""

    def __init__(self, status: int) -> None:
        """记录安全状态，异常图中不引用凭证或原错误。"""
        super().__init__("Player request unavailable")
        self.status = status


class FailureBoundary:
    """网络公开错误边界；未知 Exception 变静态503，BaseException 继续传播。"""

    def __init__(self) -> None:
        """不保存原始异常或请求。"""
        self.failure: PlayerAccessError | None = None

    def __enter__(self) -> None:
        """进入公开边界。"""

    def __exit__(
        self,
        _kind: type[BaseException] | None,
        error: BaseException | None,
        _traceback: TracebackType | None,
    ) -> bool:
        """只保存状态；离开 except 动态作用域后才抛出新错误。"""
        if not isinstance(error, Exception):
            return False
        status = 503
        if isinstance(error, PlayerAccessError):
            status = error.status
        elif isinstance(error, ToolInputError):
            status = 422
        elif isinstance(error, GameBoundaryError):
            status = 409
        self.failure = PlayerAccessError(status)
        return True


@dataclass(frozen=True)
class PlayerAccessConfig:
    """可信组装参数；provider 必须返回与进程内相同的会话/引擎/账户。"""

    connection: sqlite3.Connection = field(repr=False)
    runtime: RuntimeProvider = field(repr=False)
    clock: UtcClock = field(repr=False)
    denied_tokens: tuple[str, ...] = field(default=(), repr=False)


def token_hash(token: str) -> str:
    """只在内存计算 SHA256；SQL 边界永远只接收此摘要。"""
    return hashlib.sha256(token.encode()).hexdigest()


class PlayerAccess:
    """HTTP/MCP 共同使用的可信准入；没有协议 session 身份或玩家自报身份。"""

    def __init__(self, config: PlayerAccessConfig) -> None:
        """固定可信依赖；可变 registry 只钉扎 runtime，绝不缓存权限。"""
        self.config = config
        self._runtimes: dict[str, PlayerTools] = {}
        self._sessions: dict[tuple[str, Seat], PlayerSession] = {}
        self._denied = frozenset(map(token_hash, config.denied_tokens))
        # 仅用于显式脱敏；绝不依据此集合授予权限，每次仍读库与真实局状态。
        self._issued_secrets: set[str] = set()

    def issue(self, game_id: str, seat: Seat, expires_at: datetime) -> str:
        """仅可信内部发行；secrets 32字节，存储仅 hash，不开放发行路由。"""
        boundary = FailureBoundary()
        with boundary:
            self._session(game_id, seat)
            if expires_at <= self._now():
                raise PlayerAccessError(401)
            token = secrets.token_urlsafe(_TOKEN_BYTES)
            credentials.create_credential(
                self.config.connection,
                credentials.Credential(
                    token_hash(token), game_id, int(seat), expires_at
                ),
            )
            self._issued_secrets.add(token)
            return token
        raise _failure(boundary)

    def authenticate(self, authorization: str | None) -> PlayerSession:
        """每次重新读 hash/UTC/真实局状态；未知凭证不调用 runtime provider。"""
        boundary = FailureBoundary()
        with boundary:
            return self._authenticate(authorization)
        raise _failure(boundary)

    def _authenticate(self, authorization: str | None) -> PlayerSession:
        token = bearer_token(authorization)
        digest = token_hash(token)
        if digest in self._denied:
            raise PlayerAccessError(401)
        record = credentials.read_credential(self.config.connection, digest)
        if record is None or record.expires_at <= self._now():
            raise PlayerAccessError(401)
        return self._session(record.game_id, Seat(record.seat))

    def _session(self, game_id: str, seat: Seat) -> PlayerSession:
        if not isinstance(seat, Seat):
            raise PlayerAccessError(401)
        session = self.config.runtime(game_id, seat)
        if session.game_id != game_id or session.seat != seat:
            raise PlayerAccessError(503)
        session.tools.validate()
        if session.tools.engine.state.status in _TERMINAL:
            raise PlayerAccessError(401)
        previous = self._runtimes.setdefault(game_id, session.tools)
        if previous is not session.tools:
            raise PlayerAccessError(503)
        previous_session = self._sessions.setdefault((game_id, seat), session)
        if previous_session is not session:
            raise PlayerAccessError(503)
        return session

    def _now(self) -> datetime:
        value = self.config.clock()
        if value.tzinfo is None or value.utcoffset() is None:
            raise PlayerAccessError(503)
        return value.astimezone(UTC)

    async def call(
        self, authorization: str | None, name: str, arguments: Mapping[str, object]
    ) -> JsonObject:
        """在唯一 T17 Task 锁内重验权限并 dispatch；不吞取消或新建运行时。"""
        boundary = FailureBoundary()
        with boundary:
            session = self._authenticate(authorization)
            async with session.tools.acquire_lock():
                current = self._authenticate(authorization)
                if current.tools is not session.tools:
                    raise PlayerAccessError(503)
                known = (
                    *session.tools.secrets,
                    *self.config.denied_tokens,
                    *self._issued_secrets,
                )
                safe = _safe_arguments(arguments, authorization, known)
                return await session.dispatch(name, safe)
        raise _failure(boundary)


def _failure(boundary: FailureBoundary) -> PlayerAccessError:
    if boundary.failure is None:
        return PlayerAccessError(503)
    return boundary.failure


def bearer_token(authorization: str | None) -> str:
    """仅接受单一 Bearer header；错误永远不带原 header。"""
    if authorization is None:
        raise PlayerAccessError(401)
    parts = authorization.split()
    if len(parts) != _BEARER_PARTS or parts[0].lower() != "bearer" or not parts[1]:
        raise PlayerAccessError(401)
    return parts[1]


def _safe_arguments(
    arguments: Mapping[str, object], authorization: str | None, known: tuple[str, ...]
) -> Mapping[str, object]:
    # 当前 bearer 也属于显式秘密；不得污染共享 tools.secrets 或先落原文再脱敏。
    token = bearer_token(authorization)
    data = tool_arguments(arguments, (*known, token))
    if data.raw is not None and data.raw == data.safe:
        return arguments
    safe = data.safe
    if arguments.get("request_id") != safe.get("request_id"):
        raise ToolInputError("Invalid request identifier")
    # 留给 T17 在准入后归责 schema 失败；只传脱敏副本，不伪造规则拒绝。
    safe["_invalid_arguments"] = True
    return safe
