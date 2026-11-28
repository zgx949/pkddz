"""将冻结时间轴导出为 SRT、角色 PCM 音轨和 JSON；show 层无磁盘 IO。"""

import io
import json
import re
import wave
from collections.abc import Mapping
from dataclasses import dataclass

from pkddz.tts import SpeechAudio

type JsonValue = (
    str | int | float | bool | list["JsonValue"] | dict[str, "JsonValue"] | None
)
MILLISECONDS = 1000
SECONDS_PER_MINUTE = 60
MINUTES_PER_HOUR = 60
SEATS = (0, 1, 2)
SUPPORTED_WIDTHS = (1, 2, 3, 4)
FIRST_PRINTABLE_CODEPOINT = 32
SUBTITLE_TAG = re.compile(r"<(/?)([^<>]*)>")
TAG_NAME = re.compile(r"[a-zA-Z0-9_/]*")
FORMAT_TAGS = ("font", "b", "i", "s", "u", "br", "br/")
MAX_TAG_BYTES = 127
SRT_TIMESTAMP = r"[+-]?[0-9]+:[ \t]*[+-]?[0-9]+:[ \t]*[+-]?[0-9]+[,.][ \t]*[+-]?[0-9]+"
CUE_TIMING = re.compile(
    rf"^[ \t]*{SRT_TIMESTAMP}[ \t]*-->[ \t]*{SRT_TIMESTAMP}", re.MULTILINE
)


class ExportError(ValueError):
    """时间轴、字幕对齐或音频输入无法无损导出。"""


@dataclass(frozen=True)
class AudioSource:
    """调用方按 payload.src 绑定的 T26 元数据与已读取的 PCM WAV 字节。"""

    speech: SpeechAudio
    wav_bytes: bytes


@dataclass(frozen=True)
class _Clip:
    event_seq: int
    track: str
    start_ms: int
    duration_ms: int
    payload: dict[str, JsonValue]

    @property
    def end_ms(self) -> int:
        return self.start_ms + self.duration_ms


def _integer(value: JsonValue, name: str) -> int:
    if type(value) is not int or value < 0:
        raise ExportError(f"{name} 必须是非负整数毫秒/序号")
    return value


def _object(value: JsonValue) -> dict[str, JsonValue]:
    if not isinstance(value, dict):
        raise ExportError("需要 JSON 对象")
    return value


def _text(value: JsonValue) -> str:
    if not isinstance(value, str):
        raise ExportError("需要字符串")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as error:
        raise ExportError("文字必须可编码为 UTF-8") from error
    return value


def _clip(value: JsonValue, duration_ms: int) -> _Clip:
    item = _object(value)
    _text(item.get("id"))
    clip = _Clip(
        _integer(item.get("event_seq"), "event_seq"),
        _text(item.get("track")),
        _integer(item.get("start_ms"), "start_ms"),
        _integer(item.get("duration_ms"), "duration_ms"),
        _object(item.get("payload")),
    )
    if clip.end_ms > duration_ms:
        raise ExportError("片段超出时间轴")
    return clip


def _clips(timeline: Mapping[str, JsonValue]) -> list[_Clip]:
    duration_ms = _integer(timeline.get("duration_ms"), "duration_ms")
    values = timeline.get("clips")
    if not isinstance(values, list):
        raise ExportError("clips 必须是数组")
    clips = [_clip(value, duration_ms) for value in values]
    return sorted(clips, key=_clip_key)


def _clip_key(clip: _Clip) -> tuple[int, int, str]:
    return clip.start_ms, clip.event_seq, clip.track


def format_srt_time(time_ms: int) -> str:
    """将非负整数毫秒转为 SRT 时码，不限制小时位数；非法值抛 ExportError。"""
    value = _integer(time_ms, "time_ms")
    seconds, milliseconds = divmod(value, MILLISECONDS)
    minutes, seconds = divmod(seconds, SECONDS_PER_MINUTE)
    hours, minutes = divmod(minutes, MINUTES_PER_HOUR)
    return f"{hours:02}:{minutes:02}:{seconds:02},{milliseconds:03}"


def _subtitle_text(value: JsonValue) -> str:
    text = _text(value).replace("\r\n", "\n").replace("\r", "\n")
    if any(
        ord(char) < FIRST_PRINTABLE_CODEPOINT and char not in "\n\t" for char in text
    ):
        raise ExportError("字幕包含不支持的控制字符")
    # 空行会提前终止 SRT cue；保留显式非空行、中文及标点。
    lines = [line.strip() for line in text.split("\n") if line.strip()]
    normalized = "\n".join(lines)
    _validate_subtitle_syntax(normalized)
    return normalized


def _validate_subtitle_syntax(text: str) -> None:
    # FFmpeg 会解释标签和伪时码；实体编码又会改变普通文字，因此显式拒绝。
    if any(_is_format_tag(tag) for tag in SUBTITLE_TAG.finditer(text)):
        raise ExportError("纯文本 SRT 不支持会被消费为格式的标签")
    if any(char in text for char in "\\{}"):
        raise ExportError("纯文本 SRT 不支持标签、反斜杠或花括号结构")
    if CUE_TIMING.search(text):
        raise ExportError("字幕文字不能包含 cue 时间码行")


def _is_format_tag(tag: re.Match[str]) -> bool:
    body = tag.group(2)
    if len(body.encode("utf-8")) > MAX_TAG_BYTES:
        return False
    name = body.lstrip(" ").partition(" ")[0]
    if name.lower() in FORMAT_TAGS:
        return True
    # htmlsubtitles.c：空格前导或非 ASCII 名称是普通文字；已知标签单独处理。
    if body.startswith(" ") or TAG_NAME.fullmatch(name) is None:
        return False
    is_guillemet = tag.start() > 0 and tag.string[tag.start() - 1] == "<"
    return bool(tag.group(1)) or not is_guillemet


def _subtitle_seat(clip: _Clip) -> int:
    seat = _integer(clip.payload.get("seat"), "seat")
    if seat not in SEATS:
        raise ExportError("字幕 seat 必须为 0、1、2")
    return seat


def _matching_audio(clip: _Clip, audio: list[_Clip]) -> list[_Clip]:
    track = f"audio:{_subtitle_seat(clip)}"
    return [
        item
        for item in audio
        if (item.event_seq, item.track) == (clip.event_seq, track)
    ]


def _check_alignment(clip: _Clip, audio: list[_Clip]) -> None:
    matches = _matching_audio(clip, audio)
    if not any(
        item.start_ms <= clip.start_ms < clip.end_ms <= item.end_ms for item in matches
    ):
        raise ExportError("字幕必须位于同事件同座位的语音区间内")


def render_srt(timeline: Mapping[str, JsonValue]) -> str:
    """输出确定性 SRT，空台词省略，越过同事件语音区间或同角色重叠时拒绝。

    不同角色可同时说话。普通 &<> 原样保留；换行规范化，标签、反斜杠、
    花括号及 cue 时间码行抛 ExportError，不声称通用播放器转义兼容。
    不按字数猜测语音，不重分配时长。输入字段遵循 05 §5。
    """
    clips = _clips(timeline)
    audio = [clip for clip in clips if clip.track.startswith("audio:")]
    cues: list[str] = []
    ends = dict.fromkeys(SEATS, 0)
    for clip in clips:
        if clip.track == "subtitle":
            _append_subtitle(clip, audio, cues, ends)
    if not cues:
        return ""
    return "\n".join(cues) + "\n"


def _append_subtitle(
    clip: _Clip, audio: list[_Clip], cues: list[str], ends: dict[int, int]
) -> None:
    text = _subtitle_text(clip.payload.get("text"))
    if not text:
        return
    _check_alignment(clip, audio)
    seat = _subtitle_seat(clip)
    if clip.start_ms < ends[seat]:
        raise ExportError("同一角色字幕重叠")
    ends[seat] = clip.end_ms
    timing = f"{format_srt_time(clip.start_ms)} --> {format_srt_time(clip.end_ms)}"
    cues.append(f"{len(cues) + 1}\n{timing}\n{text}\n")


def render_timeline_json(timeline: Mapping[str, JsonValue]) -> str:
    """校验通用片段时段并原字段导出 JSON，保持数组顺序，不修改源输入。"""
    _clips(timeline)
    try:
        result = (
            json.dumps(
                dict(timeline),
                ensure_ascii=False,
                sort_keys=True,
                allow_nan=False,
                indent=2,
            )
            + "\n"
        )
        result.encode("utf-8")
    except (ValueError, TypeError, UnicodeError) as error:
        raise ExportError("时间轴不是有效 JSON") from error
    return result


@dataclass(frozen=True)
class _PCM:
    channels: int
    width: int
    rate: int
    frames: bytes

    @property
    def frame_size(self) -> int:
        return self.channels * self.width

    @property
    def format(self) -> tuple[int, int, int]:
        return self.channels, self.width, self.rate


def _read_pcm(source: AudioSource) -> _PCM:
    try:
        with wave.open(io.BytesIO(source.wav_bytes), "rb") as audio:
            pcm = _PCM(
                audio.getnchannels(),
                audio.getsampwidth(),
                audio.getframerate(),
                audio.readframes(audio.getnframes()),
            )
            expected = audio.getnframes() * pcm.frame_size
    except (wave.Error, EOFError) as error:
        raise ExportError("音频不是有效 PCM WAV") from error
    if (
        pcm.width not in SUPPORTED_WIDTHS
        or not pcm.frames
        or len(pcm.frames) != expected
    ):
        raise ExportError("PCM WAV 为空或截断")
    divisor = pcm.frame_size * pcm.rate
    duration = (len(pcm.frames) * MILLISECONDS + divisor - 1) // divisor
    if (
        type(source.speech.duration_ms) is not int
        or duration != source.speech.duration_ms
    ):
        raise ExportError("SpeechAudio 时长与 WAV 不符")
    return pcm


def _audio_item(clip: _Clip, sources: Mapping[str, AudioSource]) -> tuple[_Clip, _PCM]:
    if clip.track not in ("audio:0", "audio:1", "audio:2"):
        raise ExportError("未知角色音轨")
    src = _text(clip.payload.get("src"))
    if src not in sources:
        raise ExportError(f"未绑定本地音频: {src}")
    source = sources[src]
    pcm = _read_pcm(source)
    if source.speech.duration_ms != clip.duration_ms:
        raise ExportError("片段时长必须等于 SpeechAudio 时长，不隐式拉伸或裁剪")
    return clip, pcm


def _audio_items(
    clips: list[_Clip], sources: Mapping[str, AudioSource]
) -> list[tuple[_Clip, _PCM]]:
    items: list[tuple[_Clip, _PCM]] = []
    for clip in clips:
        if clip.track.startswith("audio:"):
            items.append(_audio_item(clip, sources))
    return items


def _silence(pcm: _PCM, frames: int) -> bytes:
    sample = bytes(pcm.width)
    if pcm.width == 1:
        sample = bytes([128])
    return sample * pcm.channels * frames


def _encode_track(pcm: _PCM, frames: bytes) -> bytes:
    output = io.BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setnchannels(pcm.channels)
        audio.setsampwidth(pcm.width)
        audio.setframerate(pcm.rate)
        audio.writeframes(frames)
    return output.getvalue()


def _place_audio(
    buffer: bytearray, item: tuple[_Clip, _PCM], ends: dict[str, int]
) -> None:
    clip, pcm = item
    if clip.start_ms < ends.get(clip.track, 0):
        raise ExportError("同一角色音频重叠，不隐式混音")
    ends[clip.track] = clip.end_ms
    # 绝对起点向上取整，不累计误差且不早于语音起点。
    start_frame = (clip.start_ms * pcm.rate + MILLISECONDS - 1) // MILLISECONDS
    start = start_frame * pcm.frame_size
    buffer[start : start + len(pcm.frames)] = pcm.frames


def _render_track(
    seat: int, items: list[tuple[_Clip, _PCM]], duration_ms: int, template: _PCM
) -> bytes:
    count = (duration_ms * template.rate + MILLISECONDS - 1) // MILLISECONDS
    buffer = bytearray(_silence(template, count))
    ends: dict[str, int] = {}
    for item in items:
        if item[0].track == f"audio:{seat}":
            _place_audio(buffer, item, ends)
    return _encode_track(template, bytes(buffer))


def render_audio_tracks(
    timeline: Mapping[str, JsonValue], sources: Mapping[str, AudioSource]
) -> dict[int, bytes]:
    """拼接三角色 PCM WAV，静音补齐整条时间轴，返回独立 seat→字节映射。

    重叠、混合 PCM 格式、缺失绑定、时长不符均抛 ExportError。
    不重采样、不混音；无音频采用 24000Hz 单声道 16 位静音。
    非整帧时刻向上取整到采样帧，误差小于一帧。
    """
    items = _audio_items(_clips(timeline), sources)
    template = _PCM(1, 2, 24000, b"")
    if items:
        template = items[0][1]
    if any(pcm.format != template.format for _, pcm in items):
        raise ExportError("角色音频必须具有相同的 PCM 格式")
    duration = _integer(timeline.get("duration_ms"), "duration_ms")
    return {seat: _render_track(seat, items, duration, template) for seat in SEATS}
