"""agents 层实例 HTTP 发送门：重建受控认证头，不继承 SDK ambient headers。"""

from dataclasses import dataclass
from errno import (
    ECONNABORTED,
    ECONNREFUSED,
    ECONNRESET,
    ENETDOWN,
    ENETUNREACH,
    EPIPE,
    ETIMEDOUT,
)
from typing import NoReturn

import httpx2

from pkddz.agents.sdk_cancellation import AttemptCancellation
from pkddz.agents.sdk_json import SDKError


@dataclass(frozen=True)
class SDKTarget:
    """由适配器固定的官方 URL 与协议头，不接受模型或环境提供值。"""

    host: str
    path: str
    headers: tuple[tuple[str, str], ...]
    origin: str | None = None

    def url(self) -> str:
        """默认官方 HTTPS；动态目标只来自已验证的服务端配置。"""
        origin = self.origin
        if origin is None:
            origin = "https://" + self.host
        return origin + self.path


class SDKRequestGuard:
    """每个绑定独立可变配置/失败槽；不修改全局环境、SDK 或 logger。"""

    def __init__(self) -> None:
        """发送前必须由本实例配置目标，错误不保存不可信头或 URL。"""
        self.target: SDKTarget | None = None
        self.error: SDKError | None = None
        self.pending: dict[httpx2.Request, _Snapshot] = {}
        self.has_network_failure = False
        self.cancellation = AttemptCancellation()

    def reset(self) -> None:
        """每次官方 attempt 独立；不允许失败 hook 留下的旧快照被复用。"""
        self.pending.clear()
        self.error = None
        self.has_network_failure = False
        self.cancellation.reset()

    def finish(self) -> None:
        """清空本次快照和取消引用；不得把已结束Task带到下一调用。"""
        self.pending.clear()
        self.cancellation.release()

    def record_transport_error(self, error: BaseException) -> None:
        """仅由 inner IO/响应流读取边界调用；本地协议/配置错误不获网络归责。"""
        if self.cancellation.current() is not None:
            self.cancellation.cleanup_failed = True
            self.has_network_failure = False
            return
        if isinstance(
            error,
            (
                ConnectionError,
                TimeoutError,
                httpx2.NetworkError,
                httpx2.TimeoutException,
                httpx2.RemoteProtocolError,
                httpx2.ProxyError,
            ),
        ) or (
            isinstance(error, OSError)
            and error.errno
            in (
                ECONNABORTED,
                ECONNREFUSED,
                ECONNRESET,
                ENETDOWN,
                ENETUNREACH,
                EPIPE,
                ETIMEDOUT,
            )
        ):
            self.has_network_failure = True

    def require_structure(self, request: httpx2.Request) -> None:
        """先验 HTTPX 公开字段类型，防本地损坏先抛 AttributeError 而失去归责。"""
        if not (
            isinstance(getattr(request, "headers", None), httpx2.Headers)
            and isinstance(getattr(request, "url", None), httpx2.URL)
            and isinstance(getattr(request, "stream", None), httpx2.AsyncByteStream)
            and isinstance(getattr(request, "method", None), str)
        ):
            self.reject()

    def reject(self) -> NoReturn:
        """固定无秘密异常；SDK 包装后仍由 network_failure 识别为本地拒绝。"""
        self.error = SDKError("SDK 请求未通过最终发送门")
        raise self.error

    async def send(self, request: httpx2.Request) -> None:
        """保持官方序列化 body；只发送固定协议头与受控 SDKConfig 凭据。"""
        self.require_structure(request)
        target = self.target
        if target is None or not _matches(request, target):
            self.reject()
        content = await request.aread()
        # SDK CUSTOM_HEADERS 可覆盖认证、Host 甚至携带未知秘密字段。
        # 不能只覆盖已知 auth 名称；重建整个发送头，签名原生 body 不改动。
        request.headers.clear()
        request.headers.update(
            {
                "host": target.host,
                "content-type": "application/json",
                "accept": "application/json",
                "content-length": str(len(content)),
            }
        )
        request.headers.update(dict(target.headers))
        self.pending[request] = _Snapshot(
            target, request.url, _headers(request), content, request.stream
        )

    async def verify(self, request: httpx2.Request, client: httpx2.AsyncClient) -> None:
        """所有 hook 之后逐值核对；不修复被篡改的 body、签名或头。"""
        self.require_structure(request)
        expected = self.pending.get(request)
        if expected is None:
            self.reject()
        content = await request.aread()
        if (
            self.target != expected.target
            or request.url != expected.url
            or not _matches(request, expected.target)
            or _headers(request) != expected.headers
            or content != expected.body
            or request.stream is not expected.stream
            or client.follow_redirects
        ):
            self.reject()


@dataclass(frozen=True)
class _Snapshot:
    target: SDKTarget
    url: httpx2.URL
    headers: tuple[tuple[bytes, bytes], ...]
    body: bytes
    stream: httpx2.SyncByteStream | httpx2.AsyncByteStream


def _headers(request: httpx2.Request) -> tuple[tuple[bytes, bytes], ...]:
    return tuple(sorted((name.lower(), value) for name, value in request.headers.raw))


def _matches(request: httpx2.Request, target: SDKTarget) -> bool:
    url = request.url
    expected = httpx2.URL(target.url())
    return (
        request.method == "POST"
        and url.scheme == expected.scheme
        and url.host == expected.host
        and url.port == expected.port
        and url.path == target.path
        and url.raw_path == expected.raw_path
        and not (url.username or url.password or url.query or url.fragment)
    )
