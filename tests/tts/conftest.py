"""TTS 测试仅在 /tmp 生成短 PCM WAV，不依赖音色或外部工具。"""

import io
import sys
import wave
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


@pytest.fixture
def audio_dir():
    with TemporaryDirectory(prefix="pkddz-tts-test-", dir="/tmp") as temporary:
        yield Path(temporary)


def pcm_wav(samples, *, rate=1000, width=2, channels=1):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as audio:
        audio.setnchannels(channels)
        audio.setsampwidth(width)
        audio.setframerate(rate)
        audio.writeframes(_sample_bytes(samples, width))
    return buffer.getvalue()


def _sample_bytes(samples, width):
    if width == 1:
        return bytes(sample + 128 for sample in samples)
    return b"".join(sample.to_bytes(width, "little", signed=True) for sample in samples)
