import asyncio
import wave

import pytest
from timeline_fixtures import ADAPTER, find, game, seats

from pkddz.show._models import TimelineError
from pkddz.show.timeline import compile_timeline
from pkddz.tts import WavImportProvider


def recording(tmp_path, frames, rate):
    path = tmp_path / f"{frames}.wav"
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(rate)
        audio.writeframes(b"\0\0" * frames)
    return path


async def test_local_pcm_offsets_and_media_envelope_binding(tmp_path):
    first = recording(tmp_path, 442, 11025)
    second = recording(tmp_path, 11025, 11025)
    third = recording(tmp_path, 24255, 11025)
    provider = WavImportProvider(
        tmp_path / "cache",
        {
            ("三", "v0"): first,
            ("要不起", "v1"): second,
            ("要不起", "v2"): third,
        },
    )
    result = await compile_timeline(game(), seats(), provider)
    assert result.timeline.duration_ms == 13598
    assert find(result.timeline, 3, "audio:0").start_ms == 1000
    assert find(result.timeline, 3, "audio:0").duration_ms == 41
    assert find(result.timeline, 5, "audio:1").start_ms == 4398
    assert find(result.timeline, 7, "audio:2").start_ms == 8598
    assert_bound_file(result.timeline, tmp_path / "cache")
    assert await compile_timeline(game(), seats(), provider) == result


def assert_bound_file(timeline, cache):
    for item in timeline.clips:
        if item.track.startswith("audio:"):
            filename = item.payload["src"].removeprefix("/media/audio/")
            envelope = item.payload["envelope"].removeprefix("/media/audio/")
            assert (cache / filename).is_file()
            assert (cache / envelope).is_file()
            assert filename.removesuffix(".wav") + ".env.json" == envelope


class CancelledProvider:
    """不等待真实时间的取消替身。"""

    async def synthesize(self, _text, _voice_id):
        """立即传播调用方取消。"""
        raise asyncio.CancelledError


async def test_cancellation_propagates_without_mutating_events():
    events = game()
    before = tuple(item.model_dump_json() for item in events)
    with pytest.raises(asyncio.CancelledError):
        await compile_timeline(events, seats(), CancelledProvider())
    assert tuple(item.model_dump_json() for item in events) == before


async def test_suspended_clock_cannot_advance():
    events = game()
    suspended = events[:3]
    from_pause = {
        "type": "TurnSuspended",
        "payload": {"turn_id": 1, "cause": "manual", "detail": ""},
        "game_clock_ms": 500,
    }
    # Construct typed events via existing concrete class API in a separate helper.
    suspended.extend(pause_events(events[2], from_pause))
    with pytest.raises(TimelineError, match="暂停"):
        await compile_timeline(suspended, seats(), CancelledProvider())


def pause_events(started, updates):
    base = started.model_dump(mode="json")
    base.update(updates)
    base["seq"] = 3
    pause = ADAPTER.validate_python(base)
    base.update(
        {
            "seq": 4,
            "type": "TurnResumed",
            "payload": {"turn_id": 1},
            "game_clock_ms": 501,
        }
    )
    return [pause, ADAPTER.validate_python(base)]
