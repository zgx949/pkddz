import hashlib

import pytest
from timeline_fixtures import (
    FakeProvider,
    append,
    find,
    finished_game,
    game,
    initial,
    seats,
    start,
)

from pkddz.engine import FoldError
from pkddz.show.compile._models import TimelineError
from pkddz.show.compile._plan import compress_think
from pkddz.show.timeline import compile_timeline
from pkddz.tts import TTSError


@pytest.mark.parametrize(
    "real,expected", [(0, 800), (1000, 800), (10000, 2398), (60000, 3000), (1, 800)]
)
def test_compression_seconds_log_and_integer_rounding(real, expected):
    assert compress_think(real) == expected


@pytest.mark.parametrize("real", [-1, 1.5, True])
def test_compression_rejects_invalid_clock(real):
    with pytest.raises(TimelineError):
        compress_think(real)


async def test_absolute_track_times_and_real_media_containment():
    compiled = await compile_timeline(game(), seats(), FakeProvider([]))
    timeline = compiled
    assert timeline.duration_ms == 13598
    expected = [
        (2, "anim:0", 0, 800),
        (3, "anim:0", 800, 600),
        (3, "audio:0", 1000, 41),
        (4, "anim:1", 1800, 2398),
        (5, "audio:1", 4398, 1000),
        (6, "anim:2", 5398, 3000),
        (7, "audio:2", 8598, 2200),
        (8, "anim:0", 10798, 800),
        (9, "anim:2", 11598, 2000),
    ]
    assert [location(timeline, seq, track) for seq, track, _, _ in expected] == expected
    assert find(timeline, 5, "anim:1").payload == {"anim": "idle"}
    assert find(timeline, 9, "anim:0").payload == {"anim": "lose"}
    assert find(timeline, 9, "anim:1").payload == {"anim": "win"}
    assert find(timeline, 2, "overlay").payload["cards_left"] == {
        "0": 20,
        "1": 17,
        "2": 17,
    }
    assert find(timeline, 3, "overlay").payload["cards_left"] == {
        "0": 19,
        "1": 17,
        "2": 17,
    }
    assert find(timeline, 9, "overlay").payload["scores"] == [-2, 1, 1]
    assert find(timeline, 7, "overlay").payload["last_move"] is None
    assert_media(timeline)


def location(timeline, seq, track):
    item = find(timeline, seq, track)
    return seq, track, item.start_ms, item.duration_ms


def assert_media(timeline):
    for item in timeline.clips:
        assert type(item.start_ms) is int
        assert type(item.duration_ms) is int
        assert (
            0
            <= item.start_ms
            <= item.start_ms + item.duration_ms
            <= timeline.duration_ms
        )
        if item.track.startswith("audio:"):
            subtitle = find(timeline, item.event_seq, "subtitle")
            assert (item.start_ms, item.duration_ms) == (
                subtitle.start_ms,
                subtitle.duration_ms,
            )
            assert item.payload["src"].startswith("/media/audio/")


async def test_determinism_independence_and_voice_mapping():
    events = game()
    original = event_hash(events)
    provider = FakeProvider([])
    first = await compile_timeline(events, seats(), provider)
    second = await compile_timeline(events, tuple(reversed(seats())), provider)
    assert first == second
    assert provider.calls == [("三", "v0"), ("要不起", "v1"), ("要不起", "v2")] * 2
    find(first, 3, "subtitle").payload["text"] = "changed"
    assert find(second, 3, "subtitle").payload["text"] == "三"
    assert event_hash(events) == original
    order = [(item.start_ms, item.event_seq, item.track) for item in second.clips]
    assert order == sorted(order)
    assert len({item.id for item in second.clips}) == len(second.clips)


def event_hash(events):
    return hashlib.sha256(
        "\n".join(item.model_dump_json() for item in events).encode()
    ).hexdigest()


async def test_suspend_resume_ignores_wall_clock_and_no_extra_show_pause():
    events = game()
    paused = events[:3]
    append(
        paused,
        "TurnSuspended",
        {"turn_id": 1, "cause": "provider_error", "detail": "offline"},
        500,
    )
    append(paused, "TurnResumed", {"turn_id": 1}, 500)
    paused.extend(resequence(events[3:], 2))
    result = await compile_timeline(paused, seats(), FakeProvider([]))
    assert result.duration_ms == 13598
    assert find(result, 2, "anim:0").duration_ms == 800
    assert find(result, 5, "audio:0").start_ms == 1000
    assert not any(item.track == "pause" for item in result.clips)


def resequence(events, delta):
    return [
        item.model_copy(update={"seq": item.seq + delta, "ts": "2026-12-01T00:00:00Z"})
        for item in events
    ]


async def test_invalid_events_and_seats_fail_before_synthesis():
    provider = FakeProvider([])
    with pytest.raises(FoldError):
        await compile_timeline(list(reversed(game())), seats(), provider)
    with pytest.raises(TimelineError, match="三个"):
        await compile_timeline(game(), seats()[:2], provider)
    wrong = (seats()[0].model_copy(update={"agent_id": "other"}), *seats()[1:])
    with pytest.raises(TimelineError, match="seat_map"):
        await compile_timeline(game(), wrong, provider)
    assert provider.calls == []


async def test_empty_and_open_prefix():
    provider = FakeProvider([])
    with pytest.raises(FoldError):
        await compile_timeline([], seats(), provider)
    events = initial()
    start(events, 1, 0)
    result = await compile_timeline(events, seats(), provider)
    assert result.duration_ms == 800
    assert provider.calls == []


async def test_bomb_has_extra_effect_and_extends_event_block():
    result = await compile_timeline(game(bomb=True), seats(), FakeProvider([]))
    effect = find(result, 3, "fx")
    assert (effect.start_ms, effect.duration_ms, effect.payload) == (
        800,
        1500,
        {"fx": "bomb"},
    )
    assert find(result, 4, "anim:1").start_ms == 2300
    assert result.duration_ms == 14098


async def test_normal_finished_game_has_exact_sum_and_complete_terminal_state():
    provider = FakeProvider([])
    result = await compile_timeline(finished_game(), seats(), provider)
    assert len(provider.calls) == 13
    # 13 thoughts*800 + 5 bombs*1500 + 4 passes*1200 + 4 passes*2400 + 2000.
    assert result.duration_ms == 34300
    final = find(result, 28, "overlay")
    assert final.start_ms == 32300
    assert final.payload["hands"] == {
        "0": "",
        "1": "88889999TTTTJJJJQ",
        "2": "QQQKKKKAAAA2222XD",
    }
    assert final.payload["cards_left"] == {"0": 0, "1": 17, "2": 17}
    assert final.payload["scores"] == [2, -1, -1]
    assert find(result, 28, "anim:0").payload == {"anim": "win"}
    assert find(result, 28, "anim:2").payload == {"anim": "lose"}
    assert find(result, 28, "fx").payload == {"fx": "spring"}
    assert_media(result)


@pytest.mark.parametrize("index,new_clock", [(3, -1), (5, 999)])
async def test_backwards_clocks_fail_before_tts(index, new_clock):
    events = game()
    events[index] = events[index].model_copy(update={"game_clock_ms": new_clock})
    provider = FakeProvider([])
    with pytest.raises(TimelineError):
        await compile_timeline(events, seats(), provider)
    assert provider.calls == []


class MissingProvider:
    """模拟资源边界失败，禁止编译器吞错并假装成功。"""

    async def synthesize(self, text, voice_id):
        """总是抛出明确领域错误。"""
        raise TTSError(f"missing {text}/{voice_id}")


async def test_resource_failure_is_not_a_silent_success():
    events = game()
    before = event_hash(events)
    with pytest.raises(TTSError, match="missing 三/v0"):
        await compile_timeline(events, seats(), MissingProvider())
    assert event_hash(events) == before
