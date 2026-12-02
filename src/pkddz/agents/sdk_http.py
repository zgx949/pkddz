"""agents 层官方 SDK 的受保护 HTTP 绑定；只允许显式 transport 级注入。"""

from asyncio import CancelledError
from collections.abc import Awaitable, Callable, Mapping
from typing import Self

import httpx2

from pkddz.agents.agent_types import ProviderFailure, RetryableProviderError
from pkddz.agents.sdk_capture import SDKCapture
from pkddz.agents.sdk_config import SDKConfig
from pkddz.agents.sdk_json import SDKError
from pkddz.agents.sdk_request_guard import SDKRequestGuard, SDKTarget
from pkddz.agents.sdk_transport import SDKGuardedTransport

type _Hooks = Mapping[str, list[Callable[..., Awaitable[None]]]]

__all__ = ["SDKHTTP"]


class SDKHTTP:
    """每个绑定自建 client；owned 只控制 inner transport 的所有权。

    裸 AsyncClient 没有公开 transport 包装 API，因此立即拒绝。
    offline 必须 MockTransport 与专用合成凭证；live 不代表全局硬控费。
    """

    def __init__(
        self,
        transport: httpx2.AsyncBaseTransport,
        *,
        owned: bool = False,
        event_hooks: _Hooks | None = None,
    ) -> None:
        """只通过公开 AsyncClient transport 构造；浅拷贝外部 hook 容器。"""
        if not isinstance(transport, httpx2.AsyncBaseTransport):
            raise ValueError("SDK HTTP 只接受 AsyncBaseTransport，不接受裸客户端")
        self.owned = owned
        self.guard = SDKRequestGuard()
        self.capture = SDKCapture()
        self.transport = SDKGuardedTransport(transport, self.guard, owned=owned)
        hooks = {}
        if event_hooks is not None:
            hooks = {name: list(values) for name, values in event_hooks.items()}
        self.client = httpx2.AsyncClient(
            transport=self.transport,
            trust_env=False,
            follow_redirects=False,
            event_hooks=hooks,
        )
        self.transport.client = self.client
        self.client.event_hooks["response"].append(self.capture.receive)

    def protect(self, target: SDKTarget, key: str) -> None:
        """两段门：hook 清洗并记快照，最终 transport 校验且不改 body。"""
        self.guard.target = target
        self.capture.key = key
        self.client.event_hooks["request"].append(self.guard.send)

    def network_failure(self) -> SDKError | RetryableProviderError | CancelledError:
        """SDK 可把任意本地异常包装为连接错误；仅可信 IO 槽允许网络退款。"""
        cancellation = self.guard.cancellation.current()
        if cancellation is not None:
            return cancellation
        if self.guard.error is not None:
            return self.guard.error
        if self.guard.has_network_failure:
            return RetryableProviderError(
                ProviderFailure.NETWORK, "供应商连接超时/中断"
            )
        self.guard.error = SDKError(
            "SDK 本地配置、请求钩子或未识别传输故障（未确认网络来源）"
        )
        return self.guard.error

    @classmethod
    def from_transport(
        cls,
        transport: httpx2.AsyncBaseTransport,
        *,
        owned: bool = False,
        event_hooks: _Hooks | None = None,
    ) -> Self:
        """可信组装可借出 transport；关闭本绑定不关闭 owned=False 的 inner。"""
        return cls(transport, owned=owned, event_hooks=event_hooks)

    @classmethod
    def live(cls) -> Self:
        """创建官方网络 transport；工厂先预检，显式关闭代理与重定向。"""
        return cls.from_transport(
            httpx2.AsyncHTTPTransport(trust_env=False), owned=True
        )

    @classmethod
    def offline(cls, config: SDKConfig, transport: httpx2.MockTransport) -> Self:
        """只接受全部截获的 MockTransport 和专用合成凭证名，不回落网络。"""
        if not config.api_key_env.startswith("PKDDZ_TEST_"):
            raise ValueError("离线模式只接受专用测试凭证名称")
        if not isinstance(transport, httpx2.MockTransport):
            raise ValueError("离线模式必须截获全部 HTTP")
        return cls.from_transport(transport, owned=True)

    async def aclose(self) -> None:
        """总是关闭自建 client/包装，只移除自有 hook，遵守 inner 所有权。"""
        hooks = self.client.event_hooks["response"]
        if self.capture.receive in hooks:
            hooks.remove(self.capture.receive)
        request_hooks = self.client.event_hooks["request"]
        if self.guard.send in request_hooks:
            request_hooks.remove(self.guard.send)
        self.guard.pending.clear()
        await self.client.aclose()
