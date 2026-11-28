"""F2/F3：从原始 RIFF 字节验证布局，并断言坏音频不进入缓存。"""

import struct
from pathlib import Path

import pytest

from pkddz.tts import InvalidAudioError, MacOSSayProvider, WavImportProvider
from pkddz.tts.audio import read_audio

STEREO_FORMAT = struct.pack("<HHIIHH", 1, 2, 1000, 4000, 4, 16)
STEREO_FRAME = struct.pack("<hh", 16384, -16384)


def _chunk(name, data):
    return name + struct.pack("<I", len(data)) + data + b"\0" * (len(data) % 2)


def _riff(body):
    return b"RIFF" + struct.pack("<I", len(body) + 4) + b"WAVE" + body


def _wav(format_data=STEREO_FORMAT, audio_data=STEREO_FRAME):
    return _riff(_chunk(b"fmt ", format_data) + _chunk(b"data", audio_data))


def _changed_format(offset, value):
    data = bytearray(STEREO_FORMAT)
    struct.pack_into("<H", data, offset, value)
    return bytes(data)


def _wrong_riff_size(delta):
    data = bytearray(_wav())
    struct.pack_into("<I", data, 4, len(data) - 8 + delta)
    return bytes(data)


@pytest.mark.parametrize(
    "data",
    [
        _wav(audio_data=STEREO_FRAME + b"\0"),
        _wav(format_data=_changed_format(12, 1)),
        _wav(format_data=_changed_format(8, 1)),
        _wav(format_data=_changed_format(14, 12)),
        b"RIFF" + struct.pack("<I", 12) + b"WAVEJUNK" + struct.pack("<I", 1),
        _riff(_wav()[12:] + b"JUNK" + struct.pack("<I", 100)),
        _wrong_riff_size(-1),
        _wrong_riff_size(1),
        _riff(_wav()[12:] + b"JUN"),
        _wav(format_data=STEREO_FORMAT[:15]),
        _riff(_chunk(b"data", STEREO_FRAME)),
        _riff(_chunk(b"fmt ", STEREO_FORMAT)),
        _riff(_chunk(b"fmt ", STEREO_FORMAT) + _wav()[12:]),
        _riff(_wav()[12:] + _chunk(b"data", STEREO_FRAME)),
        _riff(_wav()[12:] + b"JUNK" + struct.pack("<I", 1) + b"x"),
    ],
    ids=[
        "partial-stereo-frame-with-pad",
        "incorrect-block-align",
        "incorrect-byte-rate",
        "unsupported-pcm-bits",
        "junk-outside-riff",
        "junk-after-data-outside-riff",
        "riff-too-small",
        "riff-too-large",
        "truncated-chunk-header",
        "short-format",
        "missing-format",
        "missing-data",
        "duplicate-format",
        "duplicate-data",
        "missing-ancillary-padding",
    ],
)
async def test_invalid_layout_is_domain_failure_without_cached_audio(audio_dir, data):
    source = audio_dir / "source.wav"
    source.write_bytes(data)
    with pytest.raises(InvalidAudioError):
        read_audio(source)
    cache = audio_dir / "cache"
    provider = WavImportProvider(cache, {("对三", "test"): source})
    with pytest.raises(InvalidAudioError):
        await provider.synthesize("对三", "test")
    assert not list(cache.iterdir())


@pytest.mark.parametrize(
    "data",
    [
        _wav(audio_data=STEREO_FRAME + b"\0"),
        b"RIFF" + struct.pack("<I", 12) + b"WAVEJUNK" + struct.pack("<I", 1),
    ],
    ids=["partial-output-frame", "out-of-bounds-output-chunk"],
)
async def test_invalid_say_output_is_not_published(audio_dir, data):
    async def render(command, *, text, timeout_s):
        assert text and timeout_s
        Path(command[command.index("-o") + 1]).write_bytes(data)

    with pytest.raises(InvalidAudioError):
        await MacOSSayProvider(audio_dir, render).synthesize("对三")
    assert not list(audio_dir.iterdir())


@pytest.mark.parametrize("format_suffix", [b"", b"\0\0"])
def test_valid_padded_ancillary_chunks_and_integer_pcm(audio_dir, format_suffix):
    body = (
        _chunk(b"JUNK", b"odd")
        + _chunk(b"fmt ", STEREO_FORMAT + format_suffix)
        + _chunk(b"data", STEREO_FRAME * 20)
        + _chunk(b"LIST", b"metadata!")
    )
    source = audio_dir / "valid.wav"
    source.write_bytes(_riff(body))
    audio = read_audio(source)
    assert audio.duration_ms == 20
    assert audio.envelope == (0.5,)
