"""T21 N5真实task.cancel夹具；同步观测事件，不创建timer或后台补偿任务。"""

import asyncio
import json

import httpx2


class CancelCleanupStream(httpx2.AsyncByteStream):
    """在读取、迭代清理或关闭阶段组合真实取消与有限IO清理错误。"""

    def __init__(self, document, phase, failure):
        """全部响应为合成字节，事件只用于真实取消同步。"""
        self.body = json.dumps(document, ensure_ascii=False).encode()
        self.phase = phase
        self.failure = failure
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.starts = 0
        self.finals = 0
        self.closes = 0

    def fail_cleanup(self):
        """秘密只用于验证不进入SDK异常链/SQL/WAL，IO错误不携带真实凭据。"""
        error = self.failure("sk-SyntheticCancelCleanupOnly45")
        error.add_note("sk-SyntheticCancelCleanupOnly45")
        raise error from RuntimeError("sk-SyntheticCancelCleanupOnly45")

    async def __aiter__(self):
        """读取阻塞点确实由task.cancel中断，iterator finally可替换原异常。"""
        self.starts += 1
        try:
            if self.phase in ("read", "iterator"):
                self.entered.set()
                await self.release.wait()
            yield self.body
        finally:
            self.finals += 1
            if self.phase == "iterator":
                self.fail_cleanup()

    async def aclose(self):
        """关闭阻塞点也由真实取消中断；异常只在实际清理位置产生。"""
        self.closes += 1
        if self.phase == "close-wait":
            try:
                self.entered.set()
                await self.release.wait()
            finally:
                self.fail_cleanup()
        if self.phase in ("read", "close"):
            self.fail_cleanup()


def enqueue_stream(adapter, stream):
    async def send(request):
        return httpx2.Response(200, stream=stream, request=request)

    adapter.script.append(send)
