"""显式运行的真实 macOS 合成验收，不播放、不访问云服务。"""

import math
import sys
import wave
from pathlib import Path

import pytest

from pkddz.tts import MacOSSayProvider, speech_text


@pytest.mark.slow
@pytest.mark.skipif(
    sys.platform != "darwin" or not Path("/usr/bin/say").is_file(),
    reason="真实本地验收需要 macOS 系统 say",
)
async def test_real_system_default_voice(audio_dir, record_property):
    audio = await MacOSSayProvider(audio_dir).synthesize(
        speech_text(None, kind="pair", text="33")
    )
    with wave.open(str(audio.wav_path), "rb") as wav:
        assert wav.getsampwidth() == 2
        assert wav.getframerate() == 22050
        measured_ms = wav.getnframes() * 1000 / wav.getframerate()
        assert audio.duration_ms == math.ceil(measured_ms)
        record_property("wav_frames", wav.getnframes())
        record_property("wav_channels", wav.getnchannels())
    assert audio.duration_ms > 0
    assert len(audio.envelope) == math.ceil(audio.duration_ms / 20)
    assert max(audio.envelope) > 0
    assert audio.envelope_path.is_file()
    record_property("voice", "system default")
    record_property("text", "对三")
    record_property("duration_ms", audio.duration_ms)
    record_property("envelope_windows", len(audio.envelope))
