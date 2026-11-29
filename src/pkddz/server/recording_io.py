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
READ_CHUNK_BYTES = 65536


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


async def _read_stdout(stream: asyncio.StreamReader | None) -> bytes:
    if stream is None:
        raise recording_check.RecordingCheckError("探测输出管道缺失")
    output = bytearray()
    while chunk := await stream.read(READ_CHUNK_BYTES):
        output.extend(chunk)
        if len(output) > recording_check.MAX_JSON_CHARACTERS:
            raise recording_check.RecordingCheckError("探测输出超出范围")
    return bytes(output)


async def _drain_stderr(stream: asyncio.StreamReader | None) -> None:
    if stream is None:
        raise recording_check.RecordingCheckError("探测错误管道缺失")
    while await stream.read(READ_CHUNK_BYTES):
        continue


async def _collect(process: asyncio.subprocess.Process) -> ProbeOutput:
    output = asyncio.create_task(_read_stdout(process.stdout))
    errors = asyncio.create_task(_drain_stderr(process.stderr))
    try:
        await asyncio.gather(output, errors)
        returncode = await process.wait()
        return ProbeOutput(returncode, output.result())
    finally:
        output.cancel()
        errors.cancel()
        await asyncio.gather(output, errors, return_exceptions=True)


async def _reap(process: asyncio.subprocess.Process) -> None:
    # 读取任务已停止；丢弃残留管道数据，避免 kill 后 wait 被满管道阻塞。
    # 原通信异常已由主路径报告，清理读取异常不覆盖该原因；wait 仍须成功。
    await asyncio.gather(
        _drain_stderr(process.stdout),
        _drain_stderr(process.stderr),
        return_exceptions=True,
    )
    await process.wait()


async def _stop(process: asyncio.subprocess.Process) -> None:
    try:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.kill()
        await asyncio.wait_for(_reap(process), REAP_TIMEOUT_SECONDS)
    except (OSError, TimeoutError):
        raise recording_check.RecordingCheckError("探测进程回收失败") from None


async def run_ffprobe(
    command: tuple[str, ...], *, timeout_seconds: float
) -> ProbeOutput:
    """异步 argv 执行，无 shell；有界读取/等待，所有启动后退出路径回收进程。

    启动失败、超时、取消、通信错误均转为固定 RecordingCheckError。
    该低层入口仅供可信 argv 使用，普通调用方应使用 check_recording。
    """
    _timeout(timeout_seconds)
    try:
        process = await asyncio.create_subprocess_exec(
            *command,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError:
        raise recording_check.RecordingCheckError("无法启动探测工具") from None
    try:
        return await asyncio.wait_for(_collect(process), timeout_seconds)
    except TimeoutError:
        raise recording_check.RecordingCheckError("探测超时") from None
    except asyncio.CancelledError:
        raise recording_check.RecordingCheckError("探测已取消") from None
    except OSError:
        raise recording_check.RecordingCheckError("探测通信失败") from None
    finally:
        await asyncio.shield(_stop(process))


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
