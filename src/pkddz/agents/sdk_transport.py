"""agents 层最终 HTTP transport 门；在全部 hook 后、任何底层 IO 前拒绝篡改。"""

import httpx2

from pkddz.agents.sdk_request_guard import SDKRequestGuard
from pkddz.agents.sdk_response_stream import SDKResponseStream


class SDKGuardedTransport(httpx2.AsyncBaseTransport):
    """实例包装传输；owned 只决定是否关闭调用方借出的 inner。"""

    def __init__(
        self, inner: httpx2.AsyncBaseTransport, guard: SDKRequestGuard, *, owned: bool
    ) -> None:
        """不访问 AsyncClient 私有路由；client 在构造完成后显式绑定。"""
        self.inner = inner
        self.guard = guard
        self.owned = owned
        self.client: httpx2.AsyncClient | None = None
        self.is_closed = False

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        """精确快照只消费一次；失败/取消也不留下一次可重放快照。"""
        try:
            client = self.client
            if client is None or self.is_closed:
                self.guard.reject()
            await self.guard.verify(request, client)
            await self.guard.cancellation.checkpoint()
            try:
                response = await self.inner.handle_async_request(request)
            except (httpx2.TransportError, OSError) as error:
                self.guard.record_transport_error(error)
                raise
            if isinstance(response.stream, httpx2.AsyncByteStream):
                response.stream = SDKResponseStream(response.stream, self.guard)
            return response
        finally:
            self.guard.pending.pop(request, None)

    async def aclose(self) -> None:
        """始终关闭包装；仅 owned=True 关闭 inner，幂等且无后台清理。"""
        if self.is_closed:
            return
        self.is_closed = True
        self.guard.pending.clear()
        if self.owned:
            await self.inner.aclose()
