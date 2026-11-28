"""agents 层官方 SDK 的 HTTP 客户端所有权；仅显式假传输可离线。"""

from dataclasses import dataclass, field
from typing import Self

import httpx2

from pkddz.agents.sdk_capture import SDKCapture
from pkddz.agents.sdk_config import SDKConfig


@dataclass(frozen=True)
class SDKHTTP:
    """注入的 HTTP client 由调用方关闭；适配器创建的由适配器关闭。

    offline 必须接收截获全部 HTTP 的 MockTransport，并使用专用合成凭证名。
    无 offline 默认开关；live 明确创建正常网络客户端。
    """

    client: httpx2.AsyncClient
    owned: bool
    capture: SDKCapture = field(default_factory=SDKCapture)

    def __post_init__(self) -> None:
        """独占一个绑定；只附加自己的响应 hook，关闭时移除。"""
        if self.client.follow_redirects:
            raise ValueError("SDK HTTP 绑定不得自动重定向")
        if any(_capture_hook(hook) for hook in self.client.event_hooks["response"]):
            raise ValueError("HTTP client 已绑定另一个 SDK 会话")
        self.client.event_hooks["response"].append(self.capture.receive)

    @classmethod
    def live(cls) -> Self:
        """创建不信任代理环境的客户端；调用前仍须完成资源预检。"""
        return cls(
            httpx2.AsyncClient(trust_env=False, follow_redirects=False), owned=True
        )

    @classmethod
    def offline(cls, config: SDKConfig, transport: httpx2.MockTransport) -> Self:
        """只接受完整拦截传输和测试专用环境名称，不降级为真实网络。"""
        if not config.api_key_env.startswith("PKDDZ_TEST_"):
            raise ValueError("离线模式只接受专用测试凭证名称")
        if not isinstance(transport, httpx2.MockTransport):
            raise ValueError("离线模式必须截获全部 HTTP")
        return cls(httpx2.AsyncClient(transport=transport, trust_env=False), owned=True)

    async def aclose(self) -> None:
        """只关闭拥有的客户端，不关闭调用方借出的资源。"""
        hooks = self.client.event_hooks["response"]
        if self.capture.receive in hooks:
            hooks.remove(self.capture.receive)
        if self.owned:
            await self.client.aclose()


def _capture_hook(hook: object) -> bool:
    return isinstance(getattr(hook, "__self__", None), SDKCapture)
