"""agents 层单次SDK调用的真实取消事实，不让响应清理故障触发取消后重试。"""

import asyncio


class AttemptCancellation:
    """仅实例/attempt内保存事实；不修改Task、取消计数或异常清理消息。"""

    def __init__(self) -> None:
        """构造无需运行事件循环，不持有任务或用户异常。"""
        self.task: asyncio.Task[object] | None = None
        self.baseline = 0
        self.error: asyncio.CancelledError | None = None
        self.cleanup_failed = False

    def reset(self) -> None:
        """进入本次调用才捕获公开Task及计数，旧取消不能污染下一次调用。"""
        self.task = asyncio.current_task()
        self.baseline = 0
        if self.task is not None:
            self.baseline = self.task.cancelling()
        self.error = None
        self.cleanup_failed = False

    def remember(self, error: asyncio.CancelledError) -> None:
        """能观察到原CancelledError时保留该对象，仅属于当前同一调用任务。"""
        if self.task is not None and self.task is asyncio.current_task():
            self.error = error

    def current(self) -> asyncio.CancelledError | None:
        """读取公开取消事实；流finally已替换原异常时仍尊重本次真实cancel请求。"""
        task = self.task
        if task is None:
            return None
        count = task.cancelling()
        if asyncio.current_task() is not task:
            return None
        error = self.error
        if error is None and count > self.baseline:
            error = asyncio.CancelledError()
        return error

    async def checkpoint(self) -> None:
        """交付待处理取消并阻止本次新增取消后继续；旧已处理计数不阻止主动调用。"""
        task = self.task
        if task is None:
            return
        count = task.cancelling()
        if task is asyncio.current_task() and count:
            try:
                await asyncio.sleep(0)
            except asyncio.CancelledError as caught:
                self.remember(caught)
                raise
        error = self.current()
        if error is not None:
            raise error

    def release(self) -> None:
        """调用结束释放Task/异常引用，只留有限cleanup失败布尔供诊断。"""
        self.task = None
        self.error = None
