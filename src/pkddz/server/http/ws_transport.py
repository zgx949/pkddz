"""T24 ASGI 发送失败隔离；关闭不占 hub 锁且有独立硬期限。"""

import asyncio
import logging
from collections import deque
from dataclasses import dataclass, field

from starlette.websockets import WebSocket, WebSocketDisconnect, WebSocketState

_SEND_TIMEOUT = 2.0
_CLOSE_TIMEOUT = 0.1
_DIAGNOSTIC_LIMIT = 32
_LOGGER = logging.getLogger(__name__)


class _SendChildCancelledError(RuntimeError):
    """内部发送任务自行取消；与调用者对当前发送任务的取消分开处理。"""


@dataclass(frozen=True)
class TransportFailure:
    """有界内部故障留证；repr/日志不输出传输异常中的潜在秘密。"""

    send: BaseException = field(repr=False)
    close: BaseException | None = field(default=None, repr=False)


class SocketSender:
    """仅管理发送及异步关闭任务；连接移除由 hub 在发送失败后立即执行。"""

    def __init__(self) -> None:
        """保存有界诊断与在途关闭任务，消费每个任务异常。"""
        self.failures: deque[TransportFailure] = deque(maxlen=_DIAGNOSTIC_LIMIT)
        self._closing: set[asyncio.Task[None]] = set()

    async def send(self, socket: WebSocket, message: object) -> bool:
        """失败返回 False；不等待 close，也不让 close 覆盖原始发送故障。"""
        try:
            await _send_frame(socket, message)
        except (WebSocketDisconnect, OSError, TimeoutError, RuntimeError) as error:
            self.failures.append(TransportFailure(error))
            _LOGGER.warning("Sync send failed: %s", type(error).__name__)
            task = asyncio.create_task(self._close(socket, error))
            self._closing.add(task)
            task.add_done_callback(self._close_done)
            return False
        return True

    def _close_done(self, task: asyncio.Task[None]) -> None:
        self._closing.discard(task)
        if not task.cancelled() and task.exception() is not None:
            _LOGGER.error("Unexpected sync close failure")

    async def _close(self, socket: WebSocket, original: BaseException) -> None:
        if socket.application_state != WebSocketState.CONNECTED:
            return
        task = asyncio.create_task(socket.close(code=1011))
        try:
            done, _ = await asyncio.wait((task,), timeout=_CLOSE_TIMEOUT)
            if not done:
                raise TimeoutError("Sync close deadline exceeded")
            task.result()
        except (
            WebSocketDisconnect,
            OSError,
            RuntimeError,
            TimeoutError,
            asyncio.CancelledError,
        ) as error:
            self.failures.append(TransportFailure(original, error))
            _LOGGER.warning("Sync close failed: %s", type(error).__name__)
        finally:
            task.cancel()
            task.add_done_callback(_consume_close)


def _consume_close(task: asyncio.Task[None]) -> None:
    if not task.cancelled():
        task.exception()


async def _send_frame(socket: WebSocket, message: object) -> None:
    task = asyncio.create_task(socket.send_json(message))
    try:
        done, _ = await asyncio.wait((task,), timeout=_SEND_TIMEOUT)
        if not done:
            raise TimeoutError("Sync send deadline exceeded")
        _send_result(task)
    finally:
        # 不等待不配合取消的传输任务；其异常由 callback 消费，健康成员继续。
        task.cancel()
        task.add_done_callback(_consume_close)


def _send_result(task: asyncio.Task[None]) -> None:
    try:
        task.result()
    except asyncio.CancelledError as error:
        # result 是已完成子任务的同步调用：这里只可能是子任务自身取消。
        # 调用者取消在外层 await wait 传播，不在此捕获，也不猜 cancelling 计数。
        raise _SendChildCancelledError("Sync send child cancelled") from error
