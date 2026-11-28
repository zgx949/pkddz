"""在 TTS 进程边界调用本机 say，直接输出整数 PCM WAV。"""

import asyncio
import math
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from pkddz.tts.base import (
    SpeechAudio,
    SynthesisError,
    TTSError,
    encode_text,
    validate_speech,
)
from pkddz.tts.cache import cached_audio

DEFAULT_TIMEOUT_S = 30.0


class ProcessRunner(Protocol):
    """可注入的进程边界；错误应抛 SynthesisError。"""

    async def __call__(
        self, command: tuple[str, ...], *, text: str, timeout_s: float
    ) -> None:
        """执行参数列表并将台词写入标准输入，不经 shell。"""
        ...


async def run_say(command: tuple[str, ...], *, text: str, timeout_s: float) -> None:
    """执行本地命令；缺失、超时、非零退出转为 SynthesisError。

    编码在启动前完成；任何启动后的退出路径均回收子进程。
    错误不回显台词或进程标准错误。
    """
    payload = encode_text(text)
    try:
        process = await asyncio.create_subprocess_exec(
            *command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError as error:
        raise SynthesisError("无法启动本机 say，请检查系统命令是否可用") from error
    try:
        await asyncio.wait_for(process.communicate(payload), timeout_s)
    except TimeoutError as error:
        raise SynthesisError("本机 say 合成超时") from error
    except OSError as error:
        raise SynthesisError("本机 say 通信失败") from error
    finally:
        await _stop(process)
    if process.returncode != 0:
        raise SynthesisError(f"本机 say 合成失败，退出码 {process.returncode}")


async def _stop(process: asyncio.subprocess.Process) -> None:
    if process.returncode is not None:
        return
    with suppress(ProcessLookupError):
        process.kill()
    await process.communicate()


@dataclass(frozen=True)
class MacOSSayProvider:
    """用本机系统音色合成 WAV；cache_dir、进程和超时均由调用方配置。"""

    cache_dir: Path
    runner: ProcessRunner = run_say
    timeout_s: float = DEFAULT_TIMEOUT_S

    def __post_init__(self) -> None:
        """拒绝无效超时，抛 TTSError。"""
        if not math.isfinite(self.timeout_s) or self.timeout_s <= 0:
            raise TTSError("合成超时必须为正有限秒数")

    async def synthesize(self, text: str, voice_id: str = "") -> SpeechAudio:
        """按系统默认或显式 voice_id 合成并缓存，失败抛 TTSError。"""
        validate_speech(text, voice_id)

        async def render(target: Path) -> None:
            await self.runner(
                _command(target, voice_id), text=text, timeout_s=self.timeout_s
            )

        return await cached_audio(self.cache_dir, text, ("macos_say", voice_id), render)


def _command(target: Path, voice_id: str) -> tuple[str, ...]:
    command: tuple[str, ...] = (
        "/usr/bin/say",
        "--file-format=WAVE",
        "--data-format=LEI16@22050",
        "-o",
        str(target),
        "-f",
        "-",
    )
    if voice_id:
        command += ("-v", voice_id)
    return command
