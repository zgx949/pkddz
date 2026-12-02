"""agents 层可信响应流 IO 归责；公开观察者预读不改变原字节或错误来源。"""

from asyncio import CancelledError
from collections.abc import AsyncGenerator, AsyncIterator
from dataclasses import dataclass

import httpx2

from pkddz.agents.sdk_request_guard import SDKRequestGuard


@dataclass(frozen=True)
class SDKResponseStream(httpx2.AsyncByteStream):
    """仅透传 inner 字节/关闭；网络证据只来自实际 inner 迭代的有限异常。"""

    inner: httpx2.AsyncByteStream
    guard: SDKRequestGuard

    async def __aiter__(self) -> AsyncIterator[bytes]:
        """保持一次性、顺序与部分读取；取消不转成网络，生成器照原语义关闭。"""
        stream: AsyncIterator[bytes] | None = None
        try:
            stream = self.inner.__aiter__()
            try:
                async for chunk in stream:
                    yield chunk
            finally:
                if isinstance(stream, AsyncGenerator):
                    await stream.aclose()
        except CancelledError as error:
            self.guard.cancellation.remember(error)
            raise
        except (httpx2.TransportError, OSError) as error:
            self.guard.record_transport_error(error)
            raise

    async def aclose(self) -> None:
        """Response 决定何时关闭；只转发原流关闭，不关闭借用的 transport。"""
        try:
            await self.inner.aclose()
        except (httpx2.TransportError, OSError) as error:
            self.guard.record_transport_error(error)
            raise
