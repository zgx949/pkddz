"""F4：校验已有扩展整数 PCM 的必需格式字段及缓存失败边界。"""

import struct

import pytest

from pkddz.tts import InvalidAudioError, WavImportProvider
from pkddz.tts.audio import read_audio

PCM_GUID = bytes.fromhex("0100000000001000800000aa00389b71")
STEREO_FRAME = struct.pack("<hh", 16384, -16384)


def _chunk(name, data):
    return name + struct.pack("<I", len(data)) + data + b"\0" * (len(data) % 2)


def _wav(format_data):
    body = _chunk(b"fmt ", format_data) + _chunk(b"data", STEREO_FRAME)
    return b"RIFF" + struct.pack("<I", len(body) + 4) + b"WAVE" + body


def _format(valid_bits=16, cb_size=22):
    return (
        struct.pack("<HHIIHHHHI", 65534, 2, 1000, 4000, 4, 16, cb_size, valid_bits, 3)
        + PCM_GUID
    )


@pytest.mark.parametrize(
    "format_data",
    [
        _format(valid_bits=17),
        _format(cb_size=0),
        _format(cb_size=21),
        _format(cb_size=23),
        _format(cb_size=65535),
        _format() + b"\0\0",
        _format()[:18],
        _format()[:-1],
        _format()[:24] + bytes.fromhex("0300000000001000800000aa00389b71"),
    ],
    ids=[
        "original-valid-bits-17-in-16-bit-container",
        "original-cbsize-zero",
        "cbsize-below-minimum",
        "declared-extension-exceeds-fmt",
        "max-declared-extension-exceeds-fmt",
        "unaccounted-format-extension-bytes",
        "missing-extension-fields",
        "incomplete-subformat-guid",
        "float-subformat-is-not-integer-pcm",
    ],
)
async def test_invalid_extended_header_rejected_without_cache(audio_dir, format_data):
    source = audio_dir / "invalid.wav"
    source.write_bytes(_wav(format_data))
    with pytest.raises(InvalidAudioError):
        read_audio(source)
    cache = audio_dir / "cache"
    with pytest.raises(InvalidAudioError):
        await WavImportProvider(cache, {("对三", "test"): source}).synthesize(
            "对三", "test"
        )
    assert not list(cache.iterdir())


@pytest.mark.parametrize(
    "format_data",
    [
        _format(valid_bits=12),
        _format(valid_bits=16),
        _format(cb_size=24) + b"\0\0",
        _format(cb_size=23) + b"\0",
        _format()[:20] + struct.pack("<I", 0) + PCM_GUID,
    ],
    ids=[
        "original-valid-12-bits",
        "original-valid-16-bits",
        "complete-extra-extension-bytes",
        "odd-extension-size-with-riff-padding",
        "unspecified-speaker-mask",
    ],
)
async def test_valid_extended_pcm_keeps_duration_rms_and_cache(audio_dir, format_data):
    source = audio_dir / "valid.wav"
    source.write_bytes(_wav(format_data))
    audio = read_audio(source)
    assert audio.duration_ms == 1
    assert audio.envelope == (0.5,)
    provider = WavImportProvider(audio_dir / "cache", {("对三", "test"): source})
    imported = await provider.synthesize("对三", "test")
    assert imported.duration_ms == 1
    assert imported.envelope == (0.5,)
    assert imported.wav_path.read_bytes() == source.read_bytes()
    assert imported.envelope_path.is_file()
    assert await provider.synthesize("对三", "test") == imported
