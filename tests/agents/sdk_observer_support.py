"""T21 N4 公开响应观察者夹具：真实分块/预读/关闭，全部HTTP由Mock截获。"""

import asyncio
import json

import httpx2
from sdk_transport_support import TrackedTransport

from pkddz.agents.sdk_http import SDKHTTP


class BodyStream(httpx2.AsyncByteStream):
    """记录实际流迭代/关闭；故障只在真实迭代位置产生。"""

    def __init__(self, document, *, failure=None, partial=False, block=False):
        """使用JSON原字节，允许UTF8与JSON token跨块，不创建真实IO。"""
        self.body = json.dumps(document, ensure_ascii=False).encode()
        self.failure = failure
        self.partial = partial
        self.block = block
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.iterations = 0
        self.generator_closes = 0
        self.closes = 0

    async def __aiter__(self):
        """保持有限字节块顺序，取消或显式部分关闭也执行生成器清理。"""
        self.iterations += 1
        try:
            self.entered.set()
            if self.block:
                await self.release.wait()
            if self.failure is not None:
                if self.partial:
                    yield self.body[:7]
                raise self.failure("synthetic stream IO")
            for offset in range(0, len(self.body), 7):
                yield self.body[offset : offset + 7]
        finally:
            self.generator_closes += 1

    async def aclose(self):
        """与transport关闭分开计数，不能误关借出的连接池。"""
        self.closes += 1


class IteratorStartFault(httpx2.AsyncByteStream):
    """公开AsyncIterator可在建立迭代器时失败，不必是async generator首次anext。"""

    def __init__(self):
        """只记录响应流关闭，完全不连接网络。"""
        self.closes = 0

    def __aiter__(self):
        """模拟在可信流迭代入口产生的有限网络错误。"""
        raise httpx2.ReadTimeout("synthetic iterator entry IO")

    async def aclose(self):
        """保留Response的关闭语义。"""
        self.closes += 1


class CloseFault(BodyStream):
    """实际响应流关闭位置的HTTPX网络故障，不由观察hook伪造。"""

    async def aclose(self):
        """保留关闭次数并在真实关闭位置抛有限网络错误。"""
        await super().aclose()
        raise httpx2.ReadTimeout("synthetic stream close IO")


def observed_binding(adapter, observer, position, *, owned):
    hooks = {"response": []}
    if position == "before":
        hooks["response"].append(observer)
    transport = TrackedTransport(adapter.handle)
    binding = SDKHTTP.from_transport(transport, owned=owned, event_hooks=hooks)
    provider = adapter.provider_class(adapter.config, binding)
    if position == "after":
        binding.client.event_hooks["response"].append(observer)
    return provider, binding, transport, hooks


def enqueue_body(adapter, stream, responses, *, cached=False):
    async def send(request):
        response = httpx2.Response(
            200,
            stream=stream,
            headers={"content-type": "application/json"},
            request=request,
        )
        if cached:
            await response.aread()
        responses.append(response)
        return response

    adapter.script.append(send)
