"""agents 层实例 HTTP 发送门：重建受控认证头，不继承 SDK ambient headers。"""

from dataclasses import dataclass

import httpx2

from pkddz.agents.sdk_json import SDKError


@dataclass(frozen=True)
class SDKTarget:
    """由适配器固定的官方 URL 与协议头，不接受模型或环境提供值。"""

    host: str
    path: str
    headers: tuple[tuple[str, str], ...]


class SDKRequestGuard:
    """每个绑定独立可变配置/失败槽；不修改全局环境、SDK 或 logger。"""

    def __init__(self) -> None:
        """发送前必须由本实例配置目标，错误不保存不可信头或 URL。"""
        self.target: SDKTarget | None = None
        self.error: SDKError | None = None

    async def send(self, request: httpx2.Request) -> None:
        """保持官方序列化 body；只发送固定协议头与受控 SDKConfig 凭据。"""
        target = self.target
        if target is None or not _matches(request, target):
            self.error = SDKError("SDK 请求偏离固定官方目标")
            raise self.error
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


def _matches(request: httpx2.Request, target: SDKTarget) -> bool:
    url = request.url
    return (
        request.method == "POST"
        and url.scheme == "https"
        and url.host == target.host
        and url.port in (None, 443)
        and url.path == target.path
        and not (url.username or url.password or url.query or url.fragment)
    )
