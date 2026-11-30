import struct

import pytest
from tests.tts.seed3_support import pcm_wav

from pkddz.tts.audio import read_audio
from pkddz.tts.base import InvalidAudioError


@pytest.mark.parametrize("width", [1, 2, 3, 4])
def test_pcm_width_duration_and_rms(audio_dir, width):
    half_scale = 1 << (8 * width - 2)
    samples = [0] * 20 + [half_scale] * 20 + [-half_scale] * 5
    wav_path = audio_dir / "source.wav"
    wav_path.write_bytes(pcm_wav(samples, width=width))
    audio = read_audio(wav_path)
    assert audio.duration_ms == 45
    assert audio.envelope == (0.0, 0.5, 0.5)
    assert audio.envelope_path == audio_dir / "source.env.json"


def test_stereo_does_not_cancel_opposite_phases(audio_dir):
    wav_path = audio_dir / "stereo.wav"
    wav_path.write_bytes(pcm_wav([16384, -16384] * 20, channels=2))
    audio = read_audio(wav_path)
    assert audio.duration_ms == 20
    assert audio.envelope == (0.5,)


def test_envelope_windows_do_not_accumulate_rounding(audio_dir):
    # 第一窗 220 帧，第二窗 221 帧：不能每窗都取整成 220。
    wav_path = audio_dir / "11025.wav"
    wav_path.write_bytes(pcm_wav([0] * 220 + [16384] * 221, rate=11025))
    audio = read_audio(wav_path)
    assert audio.duration_ms == 40
    assert audio.envelope == (0.0, 0.5)


def test_fractional_millisecond_rounds_up(audio_dir):
    wav_path = audio_dir / "one.wav"
    wav_path.write_bytes(pcm_wav([32767], rate=44100))
    audio = read_audio(wav_path)
    assert audio.duration_ms == 1
    assert audio.envelope == (32767 / 32768,)


@pytest.mark.parametrize(
    "data",
    [b"", b"not a WAV", pcm_wav([]), pcm_wav([0] * 40)[:-2]],
    ids=["empty-file", "invalid-header", "empty-pcm", "truncated-pcm"],
)
def test_invalid_audio_fails(audio_dir, data):
    wav_path = audio_dir / "invalid.wav"
    wav_path.write_bytes(data)
    with pytest.raises(InvalidAudioError):
        read_audio(wav_path)


@pytest.mark.parametrize("field,value", [(20, 3), (24, 0), (22, 0)])
def test_invalid_wav_metadata_fails(audio_dir, field, value):
    data = bytearray(pcm_wav([0] * 40))
    struct.pack_into("<H", data, field, value)
    wav_path = audio_dir / "metadata.wav"
    wav_path.write_bytes(data)
    with pytest.raises(InvalidAudioError):
        read_audio(wav_path)


def test_missing_file_fails(audio_dir):
    with pytest.raises(InvalidAudioError):
        read_audio(audio_dir / "missing.wav")
