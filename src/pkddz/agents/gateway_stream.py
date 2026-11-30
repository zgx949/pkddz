"""agents 层显式网关有限响应流；共享官方 SDK capture/transport 不变。"""

from collections.abc import AsyncGenerator, AsyncIterator

import httpx2

from pkddz.agents.gateway_io import (
    CLOSE_SECONDS,
    GatewayIO,
    GatewayResponseLimitError,
    bounded_wait,
    public_boundary,
)
from pkddz.agents.sdk_json import SDKError

MAX_RESPONSE_BYTES = 1024 * 1024


class GatewayStream(httpx2.AsyncByteStream):
    """实际流累计限额先于所有 response hooks；实例可变以幂等关闭。"""

    def __init__(self, inner: httpx2.AsyncByteStream, state: GatewayIO) -> None:
        """不信任 Content-Length；只累计实际交给捕获器的字节。"""
        self.inner = inner
        self.state = state
        self.is_closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        """每块先检查再交付；错误、超界及取消都有限关闭原流。"""
        stream = self.inner.__aiter__()
        total = 0
        try:
            while True:
                try:
                    chunk = await bounded_wait(anext(stream), self.state)
                except StopAsyncIteration:
                    break
                total += len(chunk)
                if total > MAX_RESPONSE_BYTES:
                    raise GatewayResponseLimitError("网关响应超出一 MiB 限额")
                yield chunk
        finally:
            try:
                if isinstance(stream, AsyncGenerator):
                    await bounded_wait(
                        stream.aclose(), self.state, timeout=CLOSE_SECONDS
                    )
            finally:
                await self.aclose()

    async def aclose(self) -> None:
        """原流关闭最多一次；关闭失败不能变成可执行的成功响应。"""
        if not self.is_closed:
            self.is_closed = True
            await bounded_wait(self.inner.aclose(), self.state, timeout=CLOSE_SECONDS)


class GatewayTransport(httpx2.AsyncBaseTransport):
    """只在显式网关绑定内包装 inner；两段发送门及所有权仍由 SDKHTTP 控制。"""

    def __init__(self, inner: httpx2.AsyncBaseTransport) -> None:
        """每席独立隔离未排干操作，不修改默认官方 transport。"""
        self.inner = inner
        self.state = GatewayIO()

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        """原生响应在任意 hook/无界 aread/JSON 之前受限。"""
        if self.state.is_abandoned:
            raise SDKError("网关绑定存在未排干操作，禁止继续请求")
        response = await self.inner.handle_async_request(request)
        if not isinstance(response.stream, httpx2.AsyncByteStream):
            raise SDKError("网关需要异步响应流")
        response.stream = GatewayStream(response.stream, self.state)
        encoding = response.headers.get("content-encoding", "identity").lower()
        if encoding != "identity" or (
            response.is_stream_consumed and len(response.content) > MAX_RESPONSE_BYTES
        ):
            await response.aclose()
            raise GatewayResponseLimitError("网关响应超限或使用未协商压缩")
        return response

    async def aclose(self) -> None:
        """网关 inner 关闭有界，普通错误公开边界不携带秘密链。"""
        await public_boundary(
            bounded_wait(self.inner.aclose(), self.state, timeout=CLOSE_SECONDS)
        )
