"""agents 层有限平台重试；暂停回合并保留原平台异常链。"""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Literal

from pkddz.agents.runtime.agent_clock import TurnRuntime, provider_deadline
from pkddz.agents.runtime.agent_types import (
    PlayerBoundary,
    ProviderSuspended,
    RetryableProviderError,
    RetryPolicy,
    Wait,
)


class RetryRunner:
    """单回合可变暂停状态；不创建后台任务、不跨线程共享。"""

    def __init__(
        self,
        runtime: TurnRuntime,
        boundary: PlayerBoundary,
        policy: RetryPolicy,
        wait: Wait,
    ) -> None:
        """所有边界与退避时钟显式注入。"""
        self.runtime = runtime
        self.boundary = boundary
        self.policy = policy
        self.wait = wait
        self.is_suspended = False

    async def run[T](self, operation: Callable[[], Awaitable[T]]) -> T:
        """Arena可选按当前剩余时间包住整条重试链，退避也计入截止时间。"""
        if not self.policy.respect_deadline:
            return await self._run(operation)
        remaining = self.runtime.budget.snapshot().time_left_ms
        with provider_deadline(remaining) as deadline:
            return await self._deadline(operation, deadline)

    async def _deadline[T](
        self, operation: Callable[[], Awaitable[T]], deadline: float
    ) -> T:
        guard = asyncio.timeout_at(deadline)
        try:
            async with guard:
                return await self._run(operation)
        except TimeoutError as error:
            if not guard.expired():
                raise
            await self.pause("provider_retry_deadline")
            raise ProviderSuspended("供应商重试达到本回合时限，请开始新局") from error

    async def _run[T](self, operation: Callable[[], Awaitable[T]]) -> T:
        """仅已分类平台错误重试；max_attempts 之后保持暂停并携带原错误。"""
        for attempt in range(1, self.policy.max_attempts + 1):
            try:
                return await operation()
            except RetryableProviderError as error:
                await self.pause(f"provider_error:{error.kind.value}")
                if attempt == self.policy.max_attempts:
                    raise ProviderSuspended("供应商重试耗尽，等待人工恢复") from error
            await self.wait(self.policy.delay(attempt))
            await self.resume()
        raise RuntimeError("有效有限重试配置应当返回或抛出")

    async def pause(
        self,
        detail: str,
        *,
        cause: Literal["provider_error", "manual"] = "provider_error",
    ) -> None:
        """先暂停真实 T11，再调用持久状态边界；回调失败不恢复计时。"""
        self.runtime.budget.suspend()
        if not self.is_suspended:
            self.is_suspended = True
            await self.boundary.suspend(detail, cause=cause)

    async def resume(self) -> None:
        """人工或退避恢复；持久恢复成功后才恢复预算时钟。"""
        if self.is_suspended:
            await self.boundary.resume()
            self.runtime.budget.resume()
            self.is_suspended = False
