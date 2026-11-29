"""T-37 纯计划：整数帧号、有理时间、终点及无 IO 的编码命令。"""

from fractions import Fraction
from pathlib import Path

import pytest

from pkddz.show import offline_render


@pytest.mark.parametrize(
    ("duration", "count", "times"),
    [
        (0, 1, [Fraction(0)]),
        (1, 2, [Fraction(0), Fraction(1)]),
        (100, 4, [Fraction(0), Fraction(100, 3), Fraction(200, 3), Fraction(100)]),
        (
            101,
            5,
            [
                Fraction(0),
                Fraction(100, 3),
                Fraction(200, 3),
                Fraction(100),
                Fraction(101),
            ],
        ),
    ],
    ids=["zero-one-frame", "short-both-endpoints", "aligned", "fractional-tail"],
)
def test_frame_endpoints(duration, count, times):
    plan = offline_render.FramePlan(duration)
    assert plan.frame_count == count
    assert [plan.time_ms(i) for i in range(count)] == times
    assert plan.video_duration_s == Fraction(count, 30)


@pytest.mark.parametrize("duration", [-1, 1.0, True, "100", None])
def test_reject_invalid_duration(duration):
    with pytest.raises(offline_render.OfflineRenderError):
        offline_render.FramePlan(duration)


@pytest.mark.parametrize("index", [-1, 4, 1.0, True])
def test_reject_invalid_index(index):
    with pytest.raises(offline_render.OfflineRenderError):
        offline_render.FramePlan(100).time_ms(index)


def test_independent_large_frame_numbers_have_no_accumulated_error():
    plan = offline_render.FramePlan(86400000)
    indices = [2591999, 0, 7, 90001, 1, 2592000, 7]
    assert [plan.time_ms(i) for i in indices] == [
        Fraction(259199900, 3),
        Fraction(0),
        Fraction(700, 3),
        Fraction(9000100, 3),
        Fraction(100, 3),
        Fraction(86400000),
        Fraction(700, 3),
    ]
    assert plan.video_duration_s - Fraction(plan.duration_ms, 1000) == Fraction(1, 30)


def test_half_open_clip_boundary_and_unique_terminal_sample():
    plan = offline_render.FramePlan(101)
    times = [plan.time_ms(i) for i in range(plan.frame_count)]
    # A cue [0,100) is absent exactly at 100; the next cue starts at 100.
    assert [time for time in times if 0 <= time < 100] == times[:3]
    assert [time for time in times if 100 <= time < 101] == [Fraction(100)]
    assert times[-1] == 101
    assert times.count(Fraction(101)) == 1
    assert 0 < plan.video_duration_s - Fraction(101, 1000) < Fraction(2, 30)


@pytest.mark.parametrize(
    "indices",
    [[0], [0, 1, 2], [0, 1, 1, 3], [0, 2, 1, 3], [0, 1, 2, 3, 4], [False, 1, 2, 3]],
)
def test_incomplete_or_unsorted_frames_cannot_encode(indices):
    with pytest.raises(offline_render.OfflineRenderError):
        offline_render.validate_frame_sequence(offline_render.FramePlan(100), indices)


def test_complete_sequence_is_accepted():
    offline_render.validate_frame_sequence(offline_render.FramePlan(100), [0, 1, 2, 3])


@pytest.mark.parametrize("audio", [None, Path("/explicit/mixed audio.wav")])
def test_ffmpeg_command_is_explicit_bounded_and_no_overwrite(audio):
    plan = offline_render.FramePlan(101)
    options = offline_render.EncodeOptions(Path("/tools/ffmpeg"), Path("/owned"), audio)
    command = offline_render.ffmpeg_command(plan, options)
    assert command[0] == "/tools/ffmpeg"
    assert command[-1] == "/owned/video.mp4"
    assert command[command.index("-framerate") + 1] == "30"
    assert command[command.index("-frames:v") + 1] == "5"
    assert command[command.index("-t") + 1] == "0.166666667"
    assert "-n" in command and "-y" not in command
    assert "-loop" not in command and "-shortest" not in command
    assert "/owned/frame-%08d.png" in command
    if audio is None:
        assert "-an" in command and "-c:a" not in command
    else:
        assert str(audio) in command and "apad" in command and "aac" in command
