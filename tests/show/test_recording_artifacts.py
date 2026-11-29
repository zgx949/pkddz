import dataclasses
import json
import math
from fractions import Fraction

import pytest

from pkddz.show import recording_check
from pkddz.show.recording_check import (
    RecordingCheckError,
    RecordingExpectation,
    build_ffprobe_command,
    parse_recording_probe,
)


def probe():
    return {
        "streams": [
            {
                "index": 0,
                "codec_type": "video",
                "width": 1920,
                "height": 1080,
                "r_frame_rate": "30/1",
                "avg_frame_rate": "30/1",
                "time_base": "1/30000",
                "nb_read_frames": "30",
            },
            {"index": 1, "codec_type": "audio"},
        ],
        "format": {"duration": "1.000000"},
        "frames": [frame(index * 1000) for index in range(30)],
    }


def frame(timestamp, duration=1000):
    return {
        "media_type": "video",
        "stream_index": 0,
        "best_effort_timestamp": timestamp,
        "duration": duration,
    }


def parse(data, expected=1.0, tolerance=0.1):
    return parse_recording_probe(
        json.dumps(data), RecordingExpectation(expected, tolerance)
    )


def test_success_typed_frozen_result_and_manual_limit():
    result = parse(probe())
    assert (result.width, result.height, result.frame_rate) == (
        1920,
        1080,
        Fraction(30),
    )
    assert (result.audio_tracks, result.video_frames, result.duration_seconds) == (
        1,
        30,
        1,
    )
    assert "AC-12" in result.manual_review[1]
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.width = 640


def test_command_is_pure_explicit_argv_with_complete_frame_evidence():
    command = build_ffprobe_command("/tools/ffprobe", "/private/a ; $(echo x).mp4")
    assert isinstance(command, tuple)
    assert command[-2:] == ("-i", "/private/a ; $(echo x).mp4")
    assert "-show_frames" in command and "-count_frames" in command
    assert "avg_frame_rate" in command[command.index("-show_entries") + 1]


@pytest.mark.parametrize("rate", ["60/2", "30000/1000", "60/1", "120/1"])
def test_reasonable_r_rate_differences_confirmed_by_frames(rate):
    data = probe()
    data["streams"][0]["r_frame_rate"] = rate
    data["streams"][0]["avg_frame_rate"] = "29999999/1000000"
    assert parse(data).frame_rate == Fraction(30)


def test_millisecond_timebase_quantization_and_old_pkt_duration():
    data = probe()
    data["streams"][0]["time_base"] = "1/1000"
    data["frames"] = [frame(round(index * 1000 / 30), 33) for index in range(30)]
    data["frames"][0]["pkt_duration"] = data["frames"][0].pop("duration")
    assert parse(data).video_frames == 30


def test_multiple_audio_allowed_audio_frames_ignored():
    data = probe()
    data["streams"].append({"index": 2, "codec_type": "audio"})
    data["frames"].append({"media_type": "audio", "stream_index": 2})
    assert parse(data).audio_tracks == 2


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("width", 1280),
        ("height", 720),
        ("width", True),
        ("height", False),
        ("index", True),
        ("width", "1920"),
        ("width", 2**64),
        ("r_frame_rate", "0/1"),
        ("r_frame_rate", "30/0"),
        ("r_frame_rate", "1/0"),
        ("r_frame_rate", True),
        ("r_frame_rate", "NaN"),
        ("r_frame_rate", "Inf"),
        ("r_frame_rate", "30000000000/1000000000"),
        ("r_frame_rate", "1000000001/1"),
        ("r_frame_rate", "25/1"),
        ("r_frame_rate", "300/1"),
        ("avg_frame_rate", "30000/1001"),
        ("avg_frame_rate", "0/0"),
        ("avg_frame_rate", False),
        ("time_base", "1/100"),
        ("time_base", "1/0"),
        ("time_base", "1/1000000001"),
        ("nb_read_frames", True),
        ("nb_read_frames", "29"),
        ("nb_read_frames", "9" * 30),
        ("nb_read_frames", "３０"),
        ("nb_read_frames", "1"),
    ],
)
def test_video_fields_rejected(field, value):
    data = probe()
    data["streams"][0][field] = value
    with pytest.raises(RecordingCheckError):
        parse(data)


@pytest.mark.parametrize(
    "duration", [True, False, None, "N/A", "NaN", "Inf", "-Inf", 0, -1, "1e999", 21601]
)
def test_bad_duration(duration):
    data = probe()
    data["format"]["duration"] = duration
    with pytest.raises(RecordingCheckError):
        parse(data)


@pytest.mark.parametrize(
    "expected", [True, False, "1", float("nan"), float("inf"), 0, -1, 21601, 10**1000]
)
def test_bad_expected_duration(expected):
    with pytest.raises(RecordingCheckError):
        parse(probe(), expected)


@pytest.mark.parametrize(
    "tolerance", [True, "0.1", float("nan"), float("inf"), -1, 61, 1, 10**1000]
)
def test_bad_tolerance(tolerance):
    with pytest.raises(RecordingCheckError):
        parse(probe(), tolerance=tolerance)


def test_duration_tolerance_exact_boundary_and_independent_declaration():
    assert parse(probe(), expected=1.125, tolerance=0.125).duration_seconds == 1
    with pytest.raises(RecordingCheckError, match="整局时长"):
        parse(probe(), expected=1.126, tolerance=0.125)
    assert parse(probe(), tolerance=0).video_frames == 30


@pytest.mark.parametrize("field", ["streams", "frames", "format"])
@pytest.mark.parametrize("value", [None, True, "secret/local/path", 0])
def test_missing_or_wrong_sections(field, value):
    data = probe()
    data[field] = value
    with pytest.raises(RecordingCheckError):
        parse(data)


@pytest.mark.parametrize(
    "kind", ["no_audio", "no_video", "two_video", "duplicate_index"]
)
def test_stream_cardinality(kind):
    data = probe()
    if kind == "no_audio":
        data["streams"].pop()
    if kind == "no_video":
        data["streams"].pop(0)
    if kind == "two_video":
        data["streams"].append(dict(data["streams"][0], index=2))
    if kind == "duplicate_index":
        data["streams"][1]["index"] = 0
    with pytest.raises(RecordingCheckError):
        parse(data)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("best_effort_timestamp", True),
        ("best_effort_timestamp", -1),
        ("best_effort_timestamp", 2**64),
        ("best_effort_timestamp", 1500),
        ("best_effort_timestamp", 0),
        ("stream_index", True),
        ("stream_index", 1),
        ("duration", True),
        ("duration", 0),
        ("duration", 2000),
        ("duration", None),
        ("pkt_duration", 2000),
    ],
)
def test_vfr_and_bad_frame_data_even_when_both_rates_say_30(field, value):
    data = probe()
    data["frames"][1][field] = value
    with pytest.raises(RecordingCheckError):
        parse(data)


def test_last_frame_duration_and_cumulative_drift_cannot_hide_vfr():
    data = probe()
    data["frames"][-1]["duration"] = 2000
    with pytest.raises(RecordingCheckError):
        parse(data)
    data["frames"] = [frame(index * 1001) for index in range(30)]
    with pytest.raises(RecordingCheckError, match="时间戳"):
        parse(data)


def test_partial_frame_evidence_rejected():
    data = probe()
    data["frames"] = data["frames"][:10]
    with pytest.raises(RecordingCheckError, match="计数"):
        parse(data)
    data["streams"][0]["nb_read_frames"] = "10"
    with pytest.raises(RecordingCheckError, match="覆盖"):
        parse(data)


@pytest.mark.parametrize(
    "raw",
    [
        "{",
        "[]",
        "true",
        "null",
        '{"streams":NaN}',
        '{"x":Infinity}',
        '{"x":1e999}',
        '{"x":1,"x":2}',
        "[" * 2000,
        '{"x":' + "9" * 5000 + "}",
    ],
)
def test_bad_json_has_static_error_and_no_original_traceback(raw):
    with pytest.raises(RecordingCheckError) as error:
        parse_recording_probe(raw, RecordingExpectation(1, 0))
    assert raw not in str(error.value)
    assert error.value.__suppress_context__ or error.value.__context__ is None


def test_sensitive_bad_json_not_in_formatted_exception():
    raw = '{"private":"/secret/token=synthetic"'
    with pytest.raises(RecordingCheckError) as error:
        parse_recording_probe(raw, RecordingExpectation(1, 0))
    assert "/secret" not in str(error.value)
    assert error.value.__cause__ is None


@pytest.mark.parametrize(
    ("executable", "path"), [("", "file"), ("ffprobe", ""), ("x\0", "f"), ("x", "f\0")]
)
def test_bad_command_arguments(executable, path):
    with pytest.raises(RecordingCheckError):
        build_ffprobe_command(executable, path)


def test_oversized_json_refused_before_decode(monkeypatch):
    monkeypatch.setattr(recording_check, "MAX_JSON_CHARACTERS", 10)
    with pytest.raises(RecordingCheckError, match="超出范围"):
        parse_recording_probe(" " * 11, RecordingExpectation(1, 0))


def two_second_probe(duration="2.000000"):
    data = probe()
    data["format"]["duration"] = duration
    data["streams"][0]["nb_read_frames"] = "60"
    data["frames"] = [frame(index * 1000) for index in range(60)]
    return data


def test_decimal_boundary_accepts_original_two_point_two_and_point_two():
    assert parse(two_second_probe(), expected=2.2, tolerance=0.2).duration_seconds == 2


@pytest.mark.parametrize(
    ("duration", "expected", "tolerance"),
    [
        ("2.000000", math.nextafter(2.2, math.inf), 0.2),
        ("2.000000", 2.2, math.nextafter(0.2, 0)),
        ("1.9999999999999999", 2.2, 0.2),
    ],
)
def test_decimal_boundary_just_outside_rejected_without_epsilon(
    duration, expected, tolerance
):
    with pytest.raises(RecordingCheckError, match="整局时长"):
        parse(two_second_probe(duration), expected, tolerance)
