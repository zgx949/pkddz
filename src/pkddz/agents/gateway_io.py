"""agents 层网关专属有界等待；取消后的清理不无限拖住调用任务。"""

import asyncio
from collections.abc import Awaitable
from dataclasses import dataclass

import httpx2

from pkddz.agents.sdk_capture import UnsafeSDKResponseError
from pkddz.agents.sdk_http import SDKHTTP
from pkddz.agents.sdk_json import SDKError

CLOSE_SECONDS = 1.0


@dataclass
class GatewayIO:
    """绑定内可变隔离标记；无法排干的操作禁止本绑定后续发送。"""

    is_abandoned: bool = False


class GatewayResponseLimitError(SDKError):
    """累计字节或未协商压缩不满足网关边界，禁止解释工具。"""


def system_signal(error: Exception) -> BaseException | None:
    """普通 finally 故障不能吞掉其正在传播的取消或系统退出信号。"""
    current: BaseException | None = error
    seen: set[int] = set()
    # 沿链越过 TransportError 后，HTTPX/AnyIO 的内部取消不是玩家 Task 取消。
    # 真正 Task.cancel 仍由发送门的独立取消事实/checkpoint 优先交付。
    can_restore_cancel = True
    # 有限链必须完整保留信号；只在节点重复时终止，不能按深度静默丢信号。
    while current is not None:
        if id(current) in seen:
            break
        seen.add(id(current))
        can_restore_cancel = can_restore_cancel and not isinstance(
            current, httpx2.TransportError
        )
        if isinstance(current, (KeyboardInterrupt, SystemExit)):
            return current
        if can_restore_cancel and isinstance(current, asyncio.CancelledError):
            return current
        current = current.__context__
    return None


def _observe[T](future: asyncio.Future[T]) -> None:
    """取走迟到异常，绝不交给事件循环日志回显底层异常正文。"""
    if not future.cancelled():
        future.exception()


async def public_boundary[T](operation: Awaitable[T], http: SDKHTTP | None = None) -> T:
    """所有普通本地异常只公开固定错误；离开 except 再抛，去掉秘密异常链。"""
    failure: BaseException = SDKError("网关本地请求或关闭失败")
    try:
        return await operation
    except Exception as caught:  # noqa: BLE001  # Item96 F1 要求普通异常统一脱密边界。
        signal = system_signal(caught)
        if signal is not None:
            failure = signal
        elif http is not None and isinstance(
            caught, (UnsafeSDKResponseError, GatewayResponseLimitError)
        ):
            failure = GatewayResponseLimitError("网关响应未通过安全读取边界")
        elif http is not None:
            failure = http.network_failure()
    failure.__cause__ = None
    failure.__context__ = None
    if http is not None:
        await http.guard.cancellation.checkpoint()
    raise failure from None


async def bounded_wait[T](
    operation: Awaitable[T], state: GatewayIO, *, timeout: float | None = None
) -> T:
    """读取等待可被取消；关闭及取消排干最多各一秒，超界隔离绑定。"""
    future = asyncio.ensure_future(operation)
    future.add_done_callback(_observe)
    try:
        done, _pending = await asyncio.wait({future}, timeout=timeout)
        if not done:
            raise SDKError("网关响应关闭超时")
        return future.result()
    finally:
        if not future.done():
            was_abandoned = state.is_abandoned
            state.is_abandoned = True
            future.cancel()
            done, _pending = await asyncio.wait({future}, timeout=CLOSE_SECONDS)
            if done:
                state.is_abandoned = was_abandoned
