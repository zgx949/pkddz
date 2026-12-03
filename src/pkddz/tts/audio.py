"""在 TTS 的磁盘边界校验 PCM WAV，并计算定时音量包络。"""

import math
import wave
from pathlib import Path

from pkddz.tts.base import (
    ENVELOPE_STEP_MS,
    MILLISECONDS_PER_SECOND,
    InvalidAudioError,
    SpeechAudio,
)
from pkddz.tts.providers.wav_layout import validate_layout

SUPPORTED_WIDTHS = (1, 2, 3, 4)
UNSIGNED_SAMPLE_MIDPOINT = 128
BITS_PER_BYTE = 8


def read_audio(wav_path: Path) -> SpeechAudio:
    """读取非空整数 PCM WAV，返回时长及 20ms RMS，坏文件抛领域异常。

    支持 8/16/24/32 位、单声道及多声道；8 位按 WAV 的无符号约定解码。
    多声道按所有通道样本的能量计算，避免反相通道相互抵消。
    """
    try:
        with wav_path.open("rb") as source:
            validate_layout(source)
            source.seek(0)
            with wave.open(source, "rb") as audio:
                _validate_header(audio)
                envelope = _read_envelope(audio)
                duration_ms = _ceil_div(
                    audio.getnframes() * MILLISECONDS_PER_SECOND, audio.getframerate()
                )
    except (OSError, EOFError, wave.Error) as error:
        raise InvalidAudioError("无法读取有效的 PCM WAV") from error
    return SpeechAudio(wav_path, duration_ms, envelope)


def _validate_header(audio: wave.Wave_read) -> None:
    if audio.getsampwidth() not in SUPPORTED_WIDTHS:
        raise InvalidAudioError("只支持 8/16/24/32 位整数 PCM")
    if audio.getnframes() <= 0 or audio.getframerate() <= 0:
        raise InvalidAudioError("WAV 必须有正采样率和非空采样帧")


def _ceil_div(numerator: int, denominator: int) -> int:
    return (numerator + denominator - 1) // denominator


def _read_envelope(audio: wave.Wave_read) -> tuple[float, ...]:
    count = _ceil_div(
        audio.getnframes() * MILLISECONDS_PER_SECOND,
        audio.getframerate() * ENVELOPE_STEP_MS,
    )
    return tuple(_window_rms(audio, index) for index in range(count))


def _window_rms(audio: wave.Wave_read, index: int) -> float:
    # 用绝对时间计算边界，11025Hz 等采样率不会因逐窗取整累计漂移。
    frame_end = min(
        audio.getnframes(),
        (index + 1)
        * audio.getframerate()
        * ENVELOPE_STEP_MS
        // MILLISECONDS_PER_SECOND,
    )
    frames = frame_end - audio.tell()
    data = audio.readframes(frames)
    expected_bytes = frames * audio.getnchannels() * audio.getsampwidth()
    if len(data) != expected_bytes:
        raise InvalidAudioError("WAV 的采样数据被截断")
    if not data:
        return 0.0
    width = audio.getsampwidth()
    energy = sum(
        _sample_square(data, offset, width) for offset in range(0, len(data), width)
    )
    full_scale = 1 << (BITS_PER_BYTE * width - 1)
    return math.sqrt(energy / (len(data) // width)) / full_scale


def _sample_square(data: bytes, offset: int, width: int) -> int:
    sample = int.from_bytes(data[offset : offset + width], "little", signed=True)
    if width == 1:
        sample = data[offset] - UNSIGNED_SAMPLE_MIDPOINT
    return sample * sample
