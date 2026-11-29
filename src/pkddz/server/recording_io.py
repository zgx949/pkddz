"""T-33 opt-in IO 边界：安全探测本机录制；不挂接 CLI 或根导出。"""

import asyncio
import math
import shutil
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from pkddz.show import recording_check

MAX_TIMEOUT_SECONDS = 3600
REAP_TIMEOUT_SECONDS = 5.0
STDOUT = 1
READ_PIPES = (STDOUT, 2)


@dataclass(frozen=True)
class ProbeOutput:
    """进程退出码及 stdout 字节；不向调用方传递可能含敏感路径的 stderr。"""

    returncode: int
    stdout: bytes


@dataclass(frozen=True)
class ProbeRequest:
    """显式本机媒体路径、独立声明的整局时长以及探测超时秒数。"""

    media_path: Path
    expectation: recording_check.RecordingExpectation
    timeout_seconds: float = 120.0


class ProbeRunner(Protocol):
    """可注入异步进程边界；实现必须无 shell 且在失败/取消后回收进程。"""

    async def __call__(
        self, command: tuple[str, ...], *, timeout_seconds: float
    ) -> ProbeOutput:
        """执行 argv，超时及 IO 失败抛 RecordingCheckError，不回显输入或 stderr。"""
        ...


def _timeout(value: float) -> None:
    if type(value) not in (int, float):
        raise recording_check.RecordingCheckError("探测超时配置无效")
    if not 0 < value <= MAX_TIMEOUT_SECONDS or not math.isfinite(value):
        raise recording_check.RecordingCheckError("探测超时配置超出范围")


class _ProbeProtocol(asyncio.SubprocessProtocol):
    """回调更新本次进程与管道状态；显式拥有公开 transport，不依赖后代 EOF。"""

    def __init__(self) -> None:
        """创建独立退出/关闭确认及主路径结果，缓冲仅保留有界 stdout。"""
        loop = asyncio.get_running_loop()
        self.transport: asyncio.SubprocessTransport | None = None
        self.exited: asyncio.Future[int] = loop.create_future()
        self.closed: asyncio.Future[None] = loop.create_future()
        self.finished: asyncio.Future[ProbeOutput] = loop.create_future()
        self.open_pipes = set(READ_PIPES)
        self.output = bytearray()

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        """仅保存本次启动返回的公开子进程 transport。"""
        if not isinstance(transport, asyncio.SubprocessTransport):
            self._fail("探测进程类型无效")
            return
        self.transport = transport

    def _fail(self, message: str) -> None:
        if not self.finished.done():
            self.finished.set_exception(recording_check.RecordingCheckError(message))

    def pipe_data_received(self, fd: int, data: bytes) -> None:
        """stderr 直接丢弃；stdout 超限立即拒绝，不再缓冲后续数据。"""
        if fd != STDOUT or self.finished.done():
            return
        if len(self.output) + len(data) > recording_check.MAX_JSON_CHARACTERS:
            self._fail("探测输出超出范围")
            return
        self.output.extend(data)

    def pipe_connection_lost(self, fd: int, exc: Exception | None) -> None:
        """分别确认两个读端 EOF/关闭；通信错误不泄漏原异常。"""
        if fd not in READ_PIPES:
            return
        self.open_pipes.discard(fd)
        if exc is not None:
            self._fail("探测通信失败")
        self._finish()

    def process_exited(self) -> None:
        """立即确认直接子进程退出，不等待任何管道 EOF。"""
        if self.transport is None:
            self._fail("探测进程未连接")
            return
        returncode = self.transport.get_returncode()
        if returncode is None:
            self._fail("探测进程退出状态无效")
            return
        if not self.exited.done():
            self.exited.set_result(returncode)
        self._finish()

    def connection_lost(self, exc: Exception | None) -> None:
        """关闭确认来自底层完成回调；不能仅凭调用 close 就声称 FD 已关闭。"""
        if exc is not None:
            self._fail("探测通信失败")
        if not self.closed.done():
            self.closed.set_result(None)

    def _finish(self) -> None:
        if not self.finished.done() and not self.open_pipes and self.exited.done():
            self.finished.set_result(
                ProbeOutput(self.exited.result(), bytes(self.output))
            )


def _close_pipes(transport: asyncio.SubprocessTransport) -> None:
    # P2：只关闭自有读端；后代写端仍存活也不能延迟本进程 FD 收尾。
    for fd in READ_PIPES:
        pipe = transport.get_pipe_transport(fd)
        if pipe is not None:
            pipe.close()


async def _stop(
    transport: asyncio.SubprocessTransport, protocol: _ProbeProtocol
) -> None:
    try:
        if transport.get_returncode() is None:
            with suppress(ProcessLookupError):
                transport.kill()
        _close_pipes(transport)
        transport.close()
        await asyncio.wait_for(
            asyncio.gather(
                asyncio.shield(protocol.exited), asyncio.shield(protocol.closed)
            ),
            REAP_TIMEOUT_SECONDS,
        )
    except (OSError, TimeoutError):
        raise recording_check.RecordingCheckError("探测进程回收失败") from None
    finally:
        if not protocol.finished.done():
            protocol.finished.cancel()
        if not protocol.finished.cancelled():
            protocol.finished.exception()


async def _cleanup(
    transport: asyncio.SubprocessTransport, protocol: _ProbeProtocol
) -> None:
    cleanup = asyncio.create_task(_stop(transport, protocol))
    is_cancelled = False
    while not cleanup.done():
        try:
            await asyncio.shield(cleanup)
        except asyncio.CancelledError:
            is_cancelled = True
    cleanup.result()
    if is_cancelled:
        raise recording_check.RecordingCheckError("探测已取消") from None


async def run_ffprobe(
    command: tuple[str, ...], *, timeout_seconds: float
) -> ProbeOutput:
    """异步 argv 执行，无 shell；有界读取/等待，所有启动后退出路径回收进程。

    启动失败、超时、取消、通信错误均转为固定 RecordingCheckError。
    该低层入口仅供可信 argv 使用，普通调用方应使用 check_recording。
    """
    _timeout(timeout_seconds)
    loop = asyncio.get_running_loop()
    protocol = _ProbeProtocol()
    try:
        transport, _ = await loop.subprocess_exec(
            lambda: protocol,
            *command,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError:
        raise recording_check.RecordingCheckError("无法启动探测工具") from None
    try:
        return await asyncio.wait_for(
            asyncio.shield(protocol.finished), timeout_seconds
        )
    except TimeoutError:
        raise recording_check.RecordingCheckError("探测超时") from None
    except asyncio.CancelledError:
        raise recording_check.RecordingCheckError("探测已取消") from None
    except OSError:
        raise recording_check.RecordingCheckError("探测通信失败") from None
    finally:
        await _cleanup(transport, protocol)


def _local_command(path: Path) -> tuple[str, ...]:
    try:
        local_path = path.resolve(strict=True)
        if not local_path.is_file():
            raise recording_check.RecordingCheckError("录制文件不可用")
        executable = shutil.which("ffprobe")
        if executable is None:
            raise recording_check.RecordingCheckError("未找到探测工具")
        executable_path = Path(executable).resolve(strict=True)
    except (OSError, ValueError, RuntimeError):
        raise recording_check.RecordingCheckError("录制文件或探测工具不可用") from None
    return recording_check.build_ffprobe_command(str(executable_path), str(local_path))


async def check_recording(
    request: ProbeRequest, *, runner: ProbeRunner = run_ffprobe
) -> recording_check.RecordingMetadata:
    """显式探测现存本机文件并验证规格；不录屏，不启动服务或读取凭证。

    缺文件/工具、进程失败、坏 JSON 均抛固定 RecordingCheckError。
    返回值仍要求真实 OBS 来源及完整画面/音频人工验收。
    """
    recording_check.validate_expectation(request.expectation)
    _timeout(request.timeout_seconds)
    command = _local_command(request.media_path)
    try:
        result = await runner(command, timeout_seconds=request.timeout_seconds)
        if type(result.returncode) is not int or result.returncode != 0:
            raise recording_check.RecordingCheckError("探测工具未成功退出")
        if not isinstance(result.stdout, bytes):
            raise recording_check.RecordingCheckError("探测输出类型无效")
        text = result.stdout.decode("utf-8")
    except (OSError, TimeoutError, UnicodeError):
        raise recording_check.RecordingCheckError("探测失败或输出编码无效") from None
    return recording_check.parse_recording_probe(text, request.expectation)
