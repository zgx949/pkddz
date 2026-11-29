"""T-33：纯解析可信 ffprobe JSON 与录制规格；show 层零 IO。"""

import json
import math
import re
from dataclasses import dataclass
from fractions import Fraction

type JsonValue = (
    str | int | float | bool | list["JsonValue"] | dict[str, "JsonValue"] | None
)
WIDTH = 1920
HEIGHT = 1080
FPS = Fraction(30, 1)
PERIOD = 1 / FPS
MAX_DURATION_SECONDS = 21600
MAX_TOLERANCE_SECONDS = 60
MAX_JSON_CHARACTERS = 134217728
MAX_INTEGER = 2**63 - 1
MAX_RATE_COMPONENT = 1000000000
MAX_TIME_BASE = Fraction(1, 1000)
RATE_TOLERANCE = Fraction(1, 1000)
CONTAINER_TOLERANCE = Fraction(1, 4)
MAX_RATE = 240
MIN_VIDEO_FRAMES = 2
RATIONAL = re.compile(r"[0-9]{1,10}/[0-9]{1,10}")
MANUAL_REVIEW_REQUIRED = (
    "需人工整局通看：切镜头、暂停解说、结算、字幕、控制按钮、掉帧与音画同步",
    "规格通过不证明真实 OBS 录制或 AC-12 通过",
)
PROBE_ENTRIES = (
    "stream=index,codec_type,width,height,r_frame_rate,avg_frame_rate,"
    "time_base,nb_read_frames:format=duration:"
    "frame=media_type,stream_index,best_effort_timestamp,duration,pkt_duration"
)


class RecordingCheckError(ValueError):
    """录制规格或探测失败；消息固定，不回显路径、JSON 或原始异常。"""


@dataclass(frozen=True)
class RecordingExpectation:
    """调用方声明的整局录制总秒数及绝对容差，含解说暂停和结算留白。"""

    expected_duration_seconds: float
    duration_tolerance_seconds: float = 2.0


@dataclass(frozen=True)
class RecordingMetadata:
    """已通过机器规格的不可变元数据；manual_review 为仍须人工检查的边界。"""

    width: int
    height: int
    frame_rate: Fraction
    audio_tracks: int
    duration_seconds: float
    video_frames: int
    manual_review: tuple[str, ...] = MANUAL_REVIEW_REQUIRED


@dataclass(frozen=True)
class _Frame:
    timestamp: int
    duration: int


def build_ffprobe_command(executable: str, media_path: str) -> tuple[str, ...]:
    """构造全片只读探测 argv 元组，不访问文件；路径必须由 IO 边界可信解析。"""
    if not executable or not media_path or "\0" in executable or "\0" in media_path:
        raise RecordingCheckError("探测参数无效")
    return (
        executable,
        "-v",
        "error",
        "-show_streams",
        "-show_format",
        "-show_frames",
        "-count_frames",
        "-show_entries",
        PROBE_ENTRIES,
        "-of",
        "json",
        "-i",
        media_path,
    )


def _object(value: JsonValue) -> dict[str, JsonValue]:
    if not isinstance(value, dict):
        raise RecordingCheckError("探测数据需要对象")
    return value


def _array(value: JsonValue) -> list[JsonValue]:
    if not isinstance(value, list):
        raise RecordingCheckError("探测数据需要数组")
    return value


def _integer(value: JsonValue) -> int:
    if type(value) is not int or not 0 <= value <= MAX_INTEGER:
        raise RecordingCheckError("探测整数无效")
    return value


def _rational(value: JsonValue) -> Fraction:
    if not isinstance(value, str) or RATIONAL.fullmatch(value) is None:
        raise RecordingCheckError("探测有理数无效")
    numerator, denominator = map(int, value.split("/"))
    if not (
        0 < numerator <= MAX_RATE_COMPONENT and 0 < denominator <= MAX_RATE_COMPONENT
    ):
        raise RecordingCheckError("探测有理数超出范围")
    return Fraction(numerator, denominator)


def _seconds(value: JsonValue) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise RecordingCheckError("探测时长无效")
    try:
        result = float(value)
    except (ValueError, OverflowError):
        raise RecordingCheckError("探测时长无效") from None
    if not math.isfinite(result) or not 0 < result <= MAX_DURATION_SECONDS:
        raise RecordingCheckError("探测时长超出范围")
    return result


def validate_expectation(expectation: RecordingExpectation) -> None:
    """校验调用方声明的有限正时长和有限非负容差；无效抛 RecordingCheckError。"""
    if type(expectation.expected_duration_seconds) not in (int, float):
        raise RecordingCheckError("预期整局时长无效")
    expected = _seconds(expectation.expected_duration_seconds)
    tolerance = expectation.duration_tolerance_seconds
    if type(tolerance) not in (int, float):
        raise RecordingCheckError("时长容差无效")
    if not 0 <= tolerance <= MAX_TOLERANCE_SECONDS or not math.isfinite(tolerance):
        raise RecordingCheckError("时长容差超出范围")
    if tolerance >= expected:
        raise RecordingCheckError("时长容差必须小于预期整局时长")


def _unique_object(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    result: dict[str, JsonValue] = {}
    for key, value in pairs:
        if key in result:
            raise RecordingCheckError("探测 JSON 含重复键")
        result[key] = value
    return result


def _reject_constant(_value: str) -> None:
    raise RecordingCheckError("探测 JSON 含非有限数")


def _finite_json_float(value: str) -> float:
    result = float(value)
    if not math.isfinite(result):
        raise RecordingCheckError("探测 JSON 含非有限数")
    return result


def _decode(probe_json: str) -> dict[str, JsonValue]:
    if not isinstance(probe_json, str) or len(probe_json) > MAX_JSON_CHARACTERS:
        raise RecordingCheckError("探测 JSON 超出范围")
    try:
        value: JsonValue = json.loads(
            probe_json,
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
            parse_float=_finite_json_float,
        )
    except (ValueError, RecursionError):
        raise RecordingCheckError("探测 JSON 无效") from None
    return _object(value)


def _streams(data: dict[str, JsonValue]) -> tuple[dict[str, JsonValue], int]:
    streams = [_object(value) for value in _array(data.get("streams"))]
    indices = [_integer(stream.get("index")) for stream in streams]
    if len(indices) != len(set(indices)):
        raise RecordingCheckError("探测流索引重复")
    video = [stream for stream in streams if stream.get("codec_type") == "video"]
    audio = [stream for stream in streams if stream.get("codec_type") == "audio"]
    if len(video) != 1 or not audio:
        raise RecordingCheckError("录制必须恰有一视频流且至少一音轨")
    return video[0], len(audio)


def _frame(value: dict[str, JsonValue], video_index: int) -> _Frame:
    if _integer(value.get("stream_index")) != video_index:
        raise RecordingCheckError("逐帧数据所属流不符")
    duration = value.get("duration", value.get("pkt_duration"))
    result = _Frame(_integer(value.get("best_effort_timestamp")), _integer(duration))
    if "pkt_duration" in value and _integer(value["pkt_duration"]) != result.duration:
        raise RecordingCheckError("逐帧时长不一致")
    return result


def _frames(data: dict[str, JsonValue], video: dict[str, JsonValue]) -> list[_Frame]:
    values = [_object(value) for value in _array(data.get("frames"))]
    video_index = _integer(video.get("index"))
    frames = [
        _frame(value, video_index)
        for value in values
        if value.get("media_type") == "video"
    ]
    count = video.get("nb_read_frames")
    if not isinstance(count, str) or not count.isascii() or not count.isdecimal():
        raise RecordingCheckError("缺少完整逐帧计数")
    if (
        len(count) > len(str(MAX_INTEGER))
        or int(count) != len(frames)
        or len(frames) < MIN_VIDEO_FRAMES
    ):
        raise RecordingCheckError("完整逐帧计数不符")
    return frames


def _check_frame(
    frame: _Frame, previous: _Frame, offset: Fraction, base: Fraction
) -> None:
    if frame.timestamp <= previous.timestamp:
        raise RecordingCheckError("逐帧时间戳不递增")
    interval = (frame.timestamp - previous.timestamp) * base
    if abs(interval - PERIOD) > base or abs(offset) > base:
        raise RecordingCheckError("逐帧时间戳不是恒定 30fps")


def _cadence(frames: list[_Frame], base: Fraction, duration: float) -> None:
    if base > MAX_TIME_BASE:
        raise RecordingCheckError("逐帧时基精度不足")
    first = frames[0].timestamp
    previous = frames[0]
    for index, frame in enumerate(frames):
        if abs(frame.duration * base - PERIOD) > base:
            raise RecordingCheckError("逐帧时长不是恒定 30fps")
        if index:
            offset = (frame.timestamp - first) * base - index * PERIOD
            _check_frame(frame, previous, offset, base)
        previous = frame
    span = (frames[-1].timestamp - first + frames[-1].duration) * base
    if abs(float(span) - duration) > CONTAINER_TOLERANCE:
        raise RecordingCheckError("逐帧覆盖与容器时长不符")


def _video_spec(video: dict[str, JsonValue], frames: list[_Frame]) -> None:
    if (_integer(video.get("width")), _integer(video.get("height"))) != (WIDTH, HEIGHT):
        raise RecordingCheckError("视频必须为 1920×1080")
    rate = _rational(video.get("r_frame_rate"))
    average = _rational(video.get("avg_frame_rate"))
    # r_frame_rate 是推测基准；允许 30 的整数倍，真实节拍以全部帧为准。
    if rate > MAX_RATE or (rate / FPS).denominator != 1:
        raise RecordingCheckError("视频基准帧率不符")
    if abs(average - FPS) > RATE_TOLERANCE or len(frames) / FPS > MAX_DURATION_SECONDS:
        raise RecordingCheckError("视频平均帧率或帧数不符")


def _decimal_fraction(value: JsonValue) -> Fraction:
    # 十进制输入按原文比较；float 配置采用其最短十进制表示，不加 epsilon。
    try:
        return Fraction(str(value))
    except (ValueError, ZeroDivisionError):
        raise RecordingCheckError("探测时长无效") from None


def _check_duration(value: JsonValue, expectation: RecordingExpectation) -> float:
    duration = _seconds(value)
    difference = abs(
        _decimal_fraction(value)
        - _decimal_fraction(expectation.expected_duration_seconds)
    )
    if difference > _decimal_fraction(expectation.duration_tolerance_seconds):
        raise RecordingCheckError("录制时长不符合声明的整局时长")
    return duration


def parse_recording_probe(
    probe_json: str, expectation: RecordingExpectation
) -> RecordingMetadata:
    """纯解析可信全片 ffprobe JSON；缺证据、VFR 或规格不符抛固定领域错误。

    只证明媒体元数据及逐帧时间戳符合规格，不验证画面、可听音频或 OBS 来源。
    expectation 为人工声明的完整录制总时长，不能从待验文件反推。
    """
    validate_expectation(expectation)
    data = _decode(probe_json)
    video, audio_tracks = _streams(data)
    duration = _check_duration(_object(data.get("format")).get("duration"), expectation)
    frames = _frames(data, video)
    _video_spec(video, frames)
    _cadence(frames, _rational(video.get("time_base")), duration)
    return RecordingMetadata(WIDTH, HEIGHT, FPS, audio_tracks, duration, len(frames))
