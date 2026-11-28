"""定义独立于比赛和演出的语音提供方接口与不可变结果。"""

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

ENVELOPE_STEP_MS = 20
MILLISECONDS_PER_SECOND = 1000


class TTSError(ValueError):
    """语音输入、录音配置或本地 IO 失败，调用方应显示失败而非假音频。"""


class InvalidAudioError(TTSError):
    """文件不是非空、完整的整数 PCM WAV。"""


class SynthesisError(TTSError):
    """系统语音进程缺失、超时或非零退出。"""


@dataclass(frozen=True)
class SpeechAudio:
    """已验证的 WAV、向上取整的毫秒时长与每 20ms 的归一化 RMS。

    envelope 的最后一个窗口可不足 20ms；静音为 0，满幅为 1。
    envelope_path 保存同一组数值的 JSON 数组，不包含事件或时间轴字段。
    """

    wav_path: Path
    duration_ms: int
    envelope: tuple[float, ...]

    @property
    def envelope_path(self) -> Path:
        """返回 WAV 旁同名 .env.json 路径。"""
        return self.wav_path.with_suffix(".env.json")


class TTSProvider(Protocol):
    """按台词及调用方配置的 voice_id 异步提供语音，不选择角色。"""

    async def synthesize(self, text: str, voice_id: str) -> SpeechAudio:
        """返回缓存 WAV、时长和包络，失败抛 TTSError。

        Args:
            text: 非空台词，保持原文参与缓存键。
            voice_id: 配置的音色标识；空串在 macos_say 中表示系统默认。
        """
        ...


def validate_speech(text: str, voice_id: str) -> None:
    """拒绝空白、NUL 或不可编码为 UTF-8 的输入，失败抛 TTSError。"""
    if not text.strip() or "\0" in text or "\0" in voice_id:
        raise TTSError("台词不能为空，台词及音色标识不能包含 NUL")
    encode_text(text)
    encode_text(voice_id)


def encode_text(text: str) -> bytes:
    """在启动进程前编码文本，孤立代理字符转为 TTSError。"""
    try:
        return text.encode("utf-8")
    except UnicodeEncodeError as error:
        raise TTSError("台词及音色标识必须可编码为 UTF-8") from error
