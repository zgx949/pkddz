"""server 层同源 loopback/JSON 门；与旧 Arena 完全共用同一语义。"""

import ipaddress
import json
from urllib.parse import urlsplit

from fastapi import Request

from pkddz.server.director.referee_models import RefereeError
from pkddz.store import JsonObject

_MAX_BODY = 4096
_HOSTS = ("localhost", "127.0.0.1", "::1")


class LocalApiBoundary:
    """只从真实 peer、单一 Host 与可信端口判断同源，不读取凭证。"""

    def __init__(self, port: int) -> None:
        """端口由可信服务组装注入。"""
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

    async def private_read(self, request: Request) -> None:
        """私有审计和配置读写也要求同源自定义头，拒绝跨站 GET。"""
        await self.guard(request)
        host = _single(request, "host")
        origin = request.url.scheme + "://" + host
        referer = _single(request, "referer")
        if (
            _single(request, "x-arena-request") != "1"
            or _single(request, "sec-fetch-site") not in ("", "same-origin", "none")
            or _single(request, "origin") not in ("", origin)
            or (referer and not referer.startswith(origin + "/"))
        ):
            raise RefereeError(403, "Arena forbidden")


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


async def read_document(request: Request) -> JsonObject:
    """逐字节复用旧限长、重复JSON键和对象边界。"""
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
