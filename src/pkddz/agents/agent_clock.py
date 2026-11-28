"""agents 层供应商时间归责；真实预算账户仍使用已合 T11。"""

import asyncio
from collections.abc import Awaitable, Callable

from pkddz.agents.agent_types import AgentFault
from pkddz.engine import Budget, BudgetClockError, MillisecondClock, TurnBudget


class ProviderClock:
    """单 asyncio 下延迟结算供应商耗时，失败段排除、成功段一次计入。

    因供应商生成不是玩家工具，不虚扣查询配额充当计时预留。
    进行中的生成时间暂挂，外部 snapshot 只见已结算时间；成功返回后
    连同生成耗时检查超时，await 本身另有真实超时守卫。失败不倒退
    T11 已采样的单调时间。实例不能跨线程、不能并行生成。
    """

    def __init__(self, clock: MillisecondClock) -> None:
        """绑定原始时钟；所有采样验证单调非负整数。"""
        self._clock = clock
        self._last = 0
        self._excluded = 0
        self._pending: int | None = None
        self.raw()

    def raw(self) -> int:
        """读取实际毫秒，用于延迟与时间归责，不包含 API 密钥等数据。"""
        value = self._clock()
        if type(value) is not int or value < self._last:
            raise BudgetClockError("原始时钟须为单调非负整数")
        self._last = value
        return value

    def __call__(self) -> int:
        """返回 T11 计费时钟；pending 期间保持生成起点。"""
        current = self.raw()
        if self._pending is not None:
            current = self._pending
        return current - self._excluded

    def begin(self) -> None:
        """开始一次串行供应商尝试；重入报错。"""
        if self._pending is not None:
            raise RuntimeError("不能并行调用同座位供应商")
        self._pending = self.raw()

    def finish(self, *, platform_failure: bool) -> None:
        """明确平台失败排除本段；成功、玩家故障和未知均累计时间。"""
        if self._pending is None:
            raise RuntimeError("没有进行中的供应商尝试")
        duration = self.raw() - self._pending
        if platform_failure:
            self._excluded += duration
        self._pending = None


class TurnRuntime:
    """每回合唯一真实 T11 账户；与可信 T10 snapshot 共享此 budget。

    可变字段只属于一个 BaseAgent 的单 asyncio 驱动。外部可读 snapshot，
    不得并行 reserve/commit 或在供应商执行期间手动切换暂停。
    """

    def __init__(
        self, turn_id: int, clock: MillisecondClock, initial: Budget | None = None
    ) -> None:
        """从可信回合号、原始假/实时钟建立独立账户。"""
        if type(turn_id) is not int or turn_id < 0:
            raise ValueError("turn_id 必须为非负整数")
        self.turn_id = turn_id
        self.clock = ProviderClock(clock)
        self.budget = TurnBudget(self.clock, initial)


async def await_player_deadline[T](
    operation: Callable[[], Awaitable[T]], remaining_ms: int
) -> T:
    """等待可取消的模型/工具操作；只有本守卫到期才归责玩家超时。

    供应商 SDK 自己的 TimeoutError 不能据此推断归责，须由适配器明确
    转换为 RetryableProviderError；未分类异常保持原样。
    """
    if remaining_ms == 0:
        raise AgentFault("timeout")
    guard = asyncio.timeout(remaining_ms / 1000)
    try:
        async with guard:
            return await operation()
    except TimeoutError as error:
        if guard.expired():
            raise AgentFault("timeout") from error
        raise
