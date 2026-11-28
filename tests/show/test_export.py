import copy
import io
import json
import re
import wave
from pathlib import Path

import pytest

from pkddz.show.export import (
    AudioSource,
    ExportError,
    format_srt_time,
    render_audio_tracks,
    render_srt,
    render_timeline_json,
)
from pkddz.tts import SpeechAudio, WavImportProvider


def clip(track, start=100, duration=100, event=1, **payload):
    return {
        "id": f"e{event}:{track}",
        "event_seq": event,
        "track": track,
        "start_ms": start,
        "duration_ms": duration,
        "payload": payload,
    }


def timeline(clips=None, duration=1000):
    if clips is None:
        clips = []
    return {
        "game_id": "g_test",
        "rev": 1,
        "duration_ms": duration,
        "seats": [],
        "clips": clips,
        "markers": [{"t_ms": 100, "label": "精彩！", "kind": "highlight"}],
    }


def pair(text="这对九，你接得住？", **kwargs):
    return [
        clip("subtitle", seat=0, text=text, **kwargs),
        clip(
            "audio:0", src="/media/test.wav", envelope="/media/test.env.json", **kwargs
        ),
    ]


def wav_bytes(samples=b"\x01\x02" * 100, rate=1000, width=2, channels=1):
    output = io.BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setnchannels(channels)
        audio.setsampwidth(width)
        audio.setframerate(rate)
        audio.writeframes(samples)
    return output.getvalue()


def source(data=None, duration=100):
    if data is None:
        data = wav_bytes()
    return AudioSource(SpeechAudio(Path("test.wav"), duration, (0.5,)), data)


def read_wav(data):
    with wave.open(io.BytesIO(data), "rb") as audio:
        return audio.getparams(), audio.readframes(audio.getnframes())


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, "00:00:00,000"),
        (999, "00:00:00,999"),
        (1000, "00:00:01,000"),
        (59999, "00:00:59,999"),
        (60000, "00:01:00,000"),
        (3599999, "00:59:59,999"),
        (3600000, "01:00:00,000"),
        (360000000, "100:00:00,000"),
    ],
)
def test_srt_time_boundaries(value, expected):
    assert format_srt_time(value) == expected


@pytest.mark.parametrize("value", [-1, True, 1.5, "100", None])
def test_srt_time_invalid(value):
    with pytest.raises(ExportError):
        format_srt_time(value)


def test_srt_fixed_text_timing_order_and_parse():
    data = timeline(pair(start=61000, duration=1500, event=2) + pair(start=0), 63000)
    expected = (
        "1\n00:00:00,000 --> 00:00:00,100\n这对九，你接得住？\n\n"
        "2\n00:01:01,000 --> 00:01:02,500\n这对九，你接得住？\n\n"
    )
    assert render_srt(data) == expected
    blocks = expected.strip().split("\n\n")
    assert [block.splitlines()[0] for block in blocks] == ["1", "2"]
    assert re.fullmatch(
        r"\d{2}:\d{2}:\d{2},\d{3} --> \d{2}:\d{2}:\d{2},\d{3}",
        blocks[0].splitlines()[1],
    )


def test_multiline_markup_and_punctuation():
    text = "  炸弹！\r\n\r\n你 & 我，1 < 2，3 > 2。\r下一行。  "
    result = render_srt(timeline(pair(text)))
    assert result.split("\n", 2)[2] == ("炸弹！\n你 & 我，1 < 2，3 > 2。\n下一行。\n\n")


@pytest.mark.parametrize(
    "text",
    [
        "<b>台词</b>",
        "< font color=red>红字</font>",
        "<word>",
        "<2>",
        "<>",
        "< b >台词",
        "比较 a<b 且 c>d",
        r"台词\N下一行",
        r"{\an8}台词",
        "{普通}",
        "正常\n\n2\n00:00:01,000 --> 00:00:02,000\n伪造",
        "正常\r00:00:01.000 --> 00:00:02.000\r伪造",
        "正常\n0:0:1,0 --> 0:0:2,0\n伪造",
        "正常\n-0:0:1,0 --> +0:0:2,0\n伪造",
    ],
)
def test_unsupported_syntax_fails_without_changing_input(text):
    data = timeline(pair(text))
    before = copy.deepcopy(data)
    with pytest.raises(ExportError):
        render_srt(data)
    assert data == before


@pytest.mark.parametrize(
    "text",
    [
        "&",
        "<",
        ">",
        "&amp;",
        "甲 --> 乙",
        "<未闭合",
        "a < b，c > d",
        "1:2 --> 3号",
        "< b，c >",
        "< word>",
        "<<word>",
        "<b，c>",
        "牌数 < 10，分数 > 2",
        "1:2 --> 3:4",
        "00:00:01,000 --> 3号",
        "00:00:01 --> 00:00:02",
        "前缀00:00:01,000 --> 00:00:02,000",
    ],
)
def test_plain_symbols_are_not_encoded(text):
    assert render_srt(timeline(pair(text))).split("\n", 2)[2] == text + "\n\n"


@pytest.mark.parametrize("text", ["", " \r\n\t "])
def test_empty_text_omitted(text):
    assert render_srt(timeline(pair(text))) == ""


@pytest.mark.parametrize("text", ["\0", "\x01", "\ud800"])
def test_invalid_text_rejected(text):
    with pytest.raises(ExportError):
        render_srt(timeline(pair(text)))


@pytest.mark.parametrize(
    ("start", "duration"),
    [(99, 100), (100, 101), (200, 1), (100, 0)],
)
def test_subtitle_must_fit_speech(start, duration):
    clips = [
        clip("audio:0", src="a"),
        clip("subtitle", start, duration, seat=0, text="你好"),
    ]
    with pytest.raises(ExportError):
        render_srt(timeline(clips))


def test_subtitle_missing_audio_wrong_seat_or_event():
    data = timeline([clip("subtitle", seat=0, text="你好")])
    with pytest.raises(ExportError):
        render_srt(data)
    for audio in [clip("audio:1"), clip("audio:0", event=2)]:
        data["clips"].append(audio)
        with pytest.raises(ExportError):
            render_srt(data)


def test_overlap_policy_and_adjacent_boundaries():
    with pytest.raises(ExportError, match="重叠"):
        render_srt(timeline(pair() + pair(start=150, event=2)))
    assert "2\n" in render_srt(timeline(pair() + pair(start=200, event=2)))
    data = [*pair(), clip("audio:1"), clip("subtitle", seat=1, text="同时说话")]
    assert "同时说话" in render_srt(timeline(data))


@pytest.mark.parametrize("field", ["start_ms", "duration_ms", "event_seq"])
@pytest.mark.parametrize("value", [-1, True, 0.5])
def test_invalid_clip_times(field, value):
    clips = pair()
    clips[0][field] = value
    with pytest.raises(ExportError):
        render_srt(timeline(clips))


def test_outside_timeline_and_bad_seat():
    with pytest.raises(ExportError):
        render_srt(timeline(pair(), 199))
    clips = pair()
    clips[0]["payload"]["seat"] = 3
    with pytest.raises(ExportError):
        render_srt(timeline(clips))


def test_three_tracks_offsets_silence_and_local_wav(tmp_path):
    clips = [
        clip("audio:0", src="a"),
        clip("audio:0", 400, event=2, src="a"),
        clip("audio:2", 200, src="a"),
    ]
    tracks = render_audio_tracks(timeline(clips), {"a": source()})
    assert set(tracks) == {0, 1, 2}
    params, frames = read_wav(tracks[0])
    assert (params.nchannels, params.sampwidth, params.framerate, params.nframes) == (
        1,
        2,
        1000,
        1000,
    )
    assert frames == bytes(200) + b"\x01\x02" * 100 + bytes(
        400
    ) + b"\x01\x02" * 100 + bytes(1000)
    assert read_wav(tracks[1])[1] == bytes(2000)
    assert read_wav(tracks[2])[1][400:600] == b"\x01\x02" * 100
    path = tmp_path / "role0.wav"
    path.write_bytes(tracks[0])
    with wave.open(str(path), "rb") as audio:
        assert audio.getnframes() == 1000


@pytest.mark.parametrize("width", [1, 2, 3, 4])
def test_pcm_widths_stereo_and_silence(width):
    sample = bytes([7]) * width * 2 * 100
    binding = source(wav_bytes(sample, width=width, channels=2))
    result = render_audio_tracks(timeline([clip("audio:0", src="a")]), {"a": binding})
    frames = read_wav(result[0])[1]
    silence = bytes(100 * width * 2)
    if width == 1:
        silence = bytes([128]) * 200
    assert frames[: len(silence)] == silence
    assert frames[len(silence) : len(silence) + len(sample)] == sample


def test_nonintegral_sample_offsets_do_not_accumulate():
    binding = source(wav_bytes(b"\x01\x02" * 1, rate=11025), duration=1)
    data = timeline(
        [clip("audio:0", 1, 1, src="a"), clip("audio:0", 3, 1, event=2, src="a")], 5
    )
    params, frames = read_wav(render_audio_tracks(data, {"a": binding})[0])
    assert params.nframes == 56
    assert frames[24:26] == b"\x01\x02"
    assert frames[68:70] == b"\x01\x02"


@pytest.mark.parametrize("start", [150, 100])
def test_same_role_audio_overlap_rejected(start):
    data = timeline(
        [clip("audio:0", src="a"), clip("audio:0", start, event=2, src="a")]
    )
    with pytest.raises(ExportError, match="重叠"):
        render_audio_tracks(data, {"a": source()})


def test_missing_binding_and_wrong_duration_and_format():
    data = timeline([clip("audio:0", src="a")])
    with pytest.raises(ExportError, match="未绑定"):
        render_audio_tracks(data, {})
    with pytest.raises(ExportError, match="时长"):
        render_audio_tracks(data, {"a": source(duration=99)})
    data["clips"][0]["duration_ms"] = 101
    with pytest.raises(ExportError, match="时长"):
        render_audio_tracks(data, {"a": source()})
    data = timeline([clip("audio:0", src="a"), clip("audio:1", src="b")])
    with pytest.raises(ExportError, match="格式"):
        render_audio_tracks(
            data, {"a": source(), "b": source(wav_bytes(b"x" * 100, width=1))}
        )


@pytest.mark.parametrize("data", [b"", b"not wav", wav_bytes()[:-1], wav_bytes(b"")])
def test_invalid_wav_rejected(data):
    with pytest.raises(ExportError):
        render_audio_tracks(timeline([clip("audio:0", src="a")]), {"a": source(data)})


def test_json_roundtrip_determinism_and_input_independence():
    data = timeline(pair("中文！"))
    original = copy.deepcopy(data)
    assert json.loads(render_timeline_json(data)) == data
    assert render_timeline_json(data) == render_timeline_json(data)
    assert render_srt(data) == render_srt(data)
    bindings = {"/media/test.wav": source()}
    tracks = render_audio_tracks(data, bindings)
    assert tracks == render_audio_tracks(data, bindings)
    tracks[0] = b"changed"
    assert render_audio_tracks(data, bindings)[0] != b"changed"
    assert data == original


@pytest.mark.parametrize("duration", [0, 1, 1000])
def test_empty_timeline(duration):
    data = timeline(duration=duration)
    assert render_srt(data) == ""
    tracks = render_audio_tracks(data, {})
    assert read_wav(tracks[0])[0].nframes == duration * 24
    assert tracks[0] == tracks[1] == tracks[2]


def test_json_invalid_numbers_and_unicode():
    for value in [float("nan"), "\ud800"]:
        data = timeline()
        data["extra"] = value
        with pytest.raises(ExportError):
            render_timeline_json(data)


async def test_t26_imported_local_wav_metadata(tmp_path):
    recording = tmp_path / "recording.wav"
    recording.write_bytes(wav_bytes())
    provider = WavImportProvider(tmp_path / "cache", {("对九！", "test"): recording})
    speech = await provider.synthesize("对九！", "test")
    assert speech.duration_ms == 100
    data = timeline(pair("对九！", duration=speech.duration_ms))
    bindings = {"/media/test.wav": AudioSource(speech, speech.wav_path.read_bytes())}
    params, frames = read_wav(render_audio_tracks(data, bindings)[0])
    assert params.nframes == 1000
    assert frames[200:400] == read_wav(recording.read_bytes())[1]
    assert "00:00:00,100 --> 00:00:00,200" in render_srt(data)
