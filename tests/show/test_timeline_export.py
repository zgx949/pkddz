import io
import json
import wave
from dataclasses import dataclass

import pytest
from test_timeline_overlay import assert_contiguous, seek
from timeline_fixtures import game, seats

from pkddz.show import (
    AudioSource,
    render_audio_tracks,
    render_srt,
    render_timeline_json,
)
from pkddz.show.compile._plan import Overrides
from pkddz.show.overrides import apply_overrides
from pkddz.show.timeline import compile_timeline
from pkddz.tts import WavImportProvider


@dataclass
class BoundProvider:
    """在测试 IO 边界绑定 T26 SpeechAudio 与 T27 所需 WAV 字节。"""

    provider: WavImportProvider
    sources: dict

    async def synthesize(self, text, voice_id):
        """真实导入本地 PCM 后记录精确 URL 绑定。"""
        speech = await self.provider.synthesize(text, voice_id)
        self.sources[f"/media/audio/{speech.wav_path.name}"] = AudioSource(
            speech, speech.wav_path.read_bytes()
        )
        return speech


def pcm_recording(tmp_path, duration, amplitude):
    path = tmp_path / f"{duration}.wav"
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(1000)
        audio.writeframes(amplitude.to_bytes(2, "little", signed=True) * duration)
    return path


def provider(tmp_path):
    recordings = {
        ("三", "v0"): pcm_recording(tmp_path, 41, 1000),
        ("要不起", "v1"): pcm_recording(tmp_path, 1000, 2000),
        ("要不起", "v2"): pcm_recording(tmp_path, 2200, 3000),
        ("新台词", "v0"): pcm_recording(tmp_path, 3301, 4000),
    }
    return BoundProvider(WavImportProvider(tmp_path / "cache", recordings), {})


@pytest.mark.parametrize("edited", [False, True])
async def test_actual_t26_compile_and_t27_srt_pcm_json(tmp_path, *, edited):
    media = provider(tmp_path)
    timeline = await compiled_case(media, edited=edited)
    wire = timeline.model_dump(mode="json")
    if edited:
        assert_edited_export(timeline, media.sources)
    else:
        assert_base_export(timeline, media.sources)
    encoded = render_timeline_json(wire)
    decoded = json.loads(encoded)
    assert set(decoded) == {
        "game_id",
        "rev",
        "duration_ms",
        "seats",
        "clips",
        "markers",
    }
    assert decoded["game_id"] == "timeline"
    assert [item["voice"] for item in decoded["seats"]] == ["v0", "v1", "v2"]
    assert "snapshots" not in decoded
    assert_contiguous(timeline)
    assert seek(timeline, timeline.duration_ms)["scores"] == [-2, 1, 1]


async def compiled_case(media, *, edited):
    if not edited:
        return await compile_timeline(game(), seats(), media)
    changes = Overrides.model_validate(
        {
            "base_rev": 1,
            "edits": [
                {"event_seq": 2, "op": "set_think_ms", "duration_ms": 2500},
                {"event_seq": 3, "op": "set_taunt", "text": "新台词"},
                {"event_seq": 3, "op": "slowmo", "rate": 0.5},
                {
                    "event_seq": 3,
                    "op": "insert_pause",
                    "after": True,
                    "duration_ms": 4000,
                },
            ],
        }
    )
    return await apply_overrides(game(), seats(), media, changes)


def assert_base_export(timeline, sources):
    wire = timeline.model_dump(mode="json")
    assert timeline.duration_ms == 13598
    assert render_srt(wire) == (
        "1\n00:00:01,000 --> 00:00:01,041\n三\n\n"
        "2\n00:00:04,398 --> 00:00:05,398\n要不起\n\n"
        "3\n00:00:08,598 --> 00:00:10,798\n要不起\n\n"
    )
    tracks = render_audio_tracks(wire, sources)
    assert set(tracks) == {0, 1, 2}
    assert_track(tracks[0], (13598, 1000, 41, 1000))
    assert_track(tracks[1], (13598, 4398, 1000, 2000))
    assert_track(tracks[2], (13598, 8598, 2200, 3000))


def assert_edited_export(timeline, sources):
    wire = timeline.model_dump(mode="json")
    assert timeline.duration_ms == 21999
    assert render_srt(wire) == (
        "1\n00:00:02,900 --> 00:00:06,201\n新台词\n\n"
        "2\n00:00:12,799 --> 00:00:13,799\n要不起\n\n"
        "3\n00:00:16,999 --> 00:00:19,199\n要不起\n\n"
    )
    tracks = render_audio_tracks(wire, sources)
    assert_track(tracks[0], (21999, 2900, 3301, 4000))
    assert_track(tracks[1], (21999, 12799, 1000, 2000))
    assert_track(tracks[2], (21999, 16999, 2200, 3000))


def assert_track(data, expected):
    duration, offset, frames, amplitude = expected
    with wave.open(io.BytesIO(data), "rb") as audio:
        assert (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) == (
            1,
            2,
            1000,
        )
        assert audio.getnframes() == duration
        actual = audio.readframes(duration)
    signal = amplitude.to_bytes(2, "little", signed=True) * frames
    assert actual == b"\0\0" * offset + signal + b"\0\0" * (duration - offset - frames)
