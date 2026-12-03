"""T24 独立裁判认证及 Q019 本机来源判断；不读取或记录凭证。"""

import hashlib
import hmac
from urllib.parse import urlsplit

from fastapi import Request, WebSocket

from pkddz.server.director.referee_models import RefereeAuth, RefereeError

_LOCAL = frozenset(("127.0.0.1", "::1", "localhost", "testclient"))


def local_peer(host: str | None) -> bool:
    """只使用实际 ASGI peer，绝不信任 X-Forwarded-For。"""
    return host in _LOCAL


def local_origin(value: str) -> bool:
    """Q019：只接受本机 HTTP(S) Origin，拒绝伪 hostname/用户信息。"""
    try:
        parsed = urlsplit(value)
        _ = parsed.port  # 访问属性才能拒绝非法端口；urlsplit 本身不验证。
        return (
            parsed.scheme in ("http", "https")
            and parsed.hostname in _LOCAL - {"testclient"}
            and parsed.username is None
            and parsed.password is None
            and parsed.path in ("", "/")
            and not parsed.query
            and not parsed.fragment
        )
    except ValueError:
        return False


def bearer(value: str) -> str | None:
    """严格拆分 Bearer；无效形状只返回 None，不回显输入。"""
    scheme, separator, token = value.partition(" ")
    if scheme.lower() != "bearer" or not separator or not token:
        return None
    if any(character.isspace() for character in token):
        return None
    return token


class RefereeAuthenticator:
    """只比较独立裁判 token 的定长摘要，不查询玩家凭证表。"""

    def __init__(self, auth: RefereeAuth) -> None:
        """缓存摘要；原凭证只保留在可信启动配置内。"""
        self._digest = hashlib.sha256(auth.token.encode()).digest()

    def matches(self, token: str | None) -> bool:
        """始终执行 compare_digest；缺凭证也不绕过比较。"""
        candidate = ""
        if token is not None:
            candidate = token
        digest = hashlib.sha256(candidate.encode()).digest()
        matched = hmac.compare_digest(self._digest, digest)
        return matched and token is not None

    async def require(self, request: Request) -> None:
        """裁判 HTTP 路由认证；重复 Authorization 或玩家 token 均为 401。"""
        values = request.headers.getlist("authorization")
        candidate = None
        if len(values) == 1:
            candidate = bearer(values[0])
        if not self.matches(candidate):
            raise RefereeError(401, "Referee authentication required")


def check_origin(socket: WebSocket) -> None:
    """在 accept 前执行 Q019 Origin/peer 规则。"""
    origins = socket.headers.getlist("origin")
    peer = socket.client
    host = None
    if peer is not None:
        host = peer.host
    if not origins and local_peer(host):
        return
    if len(origins) != 1 or not local_origin(origins[0]):
        raise RefereeError(403, "Origin not allowed")
