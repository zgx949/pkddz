"""agents 层供应商时间归责；真实预算账户仍使用已合 T11。"""

import asyncio
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from pkddz.agents.runtime.agent_types import AgentFault
from pkddz.engine import Budget, BudgetClockError, MillisecondClock, TurnBudget

_DEADLINE: ContextVar[float | None] = ContextVar("provider_deadline", default=None)


@contextmanager
def provider_deadline(remaining_ms: int) -> Iterator[float]:
    """同Task共享有限重试绝对截止时间，取消时区分到期与人工停止。"""
    deadline = asyncio.get_running_loop().time() + remaining_ms / 1000
    token = _DEADLINE.set(deadline)
    try:
        yield deadline
    finally:
        _DEADLINE.reset(token)


def provider_deadline_expired() -> bool:
    """可信时间守卫到期才允许把取消作为该次超时保守结算。"""
    deadline = _DEADLINE.get()
    return deadline is not None and asyncio.get_running_loop().time() >= deadline


class ProviderClock:
    """始终返回真实单调毫秒；归责退款由真实 T11 跟踪区间结算。"""

    def __init__(self, clock: MillisecondClock) -> None:
        """绑定原始时钟；所有采样验证单调非负整数。"""
        self._clock = clock
        self._last = 0
        self.raw()

    def raw(self) -> int:
        """读取实际毫秒，用于延迟与时间归责，不包含 API 密钥等数据。"""
        value = self._clock()
        if type(value) is not int or value < self._last:
            raise BudgetClockError("原始时钟须为单调非负整数")
        self._last = value
        return value

    def __call__(self) -> int:
        """实时预算采样不冻结、不减去已失败区间的原始时钟。"""
        return self.raw()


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
