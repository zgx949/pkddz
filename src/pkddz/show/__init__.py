"""演出层：事件编译为时间轴，导演覆盖。"""

from pkddz.show.compile._models import (
    Clip,
    Marker,
    SeatPresentation,
    Timeline,
    TimelineError,
)
from pkddz.show.compile._plan import Overrides
from pkddz.show.compile._speech_plan import DEFAULT_VOICE_PROFILES
from pkddz.show.drama import DramaCue, drama_cues, showmatch_drama_cues
from pkddz.show.export import (
    AudioSource,
    ExportError,
    JsonValue,
    format_srt_time,
    render_audio_tracks,
    render_srt,
    render_timeline_json,
)
from pkddz.show.overrides import apply_overrides
from pkddz.show.timeline import compile_timeline

__all__ = [
    "DEFAULT_VOICE_PROFILES",
    "AudioSource",
    "Clip",
    "DramaCue",
    "ExportError",
    "JsonValue",
    "Marker",
    "Overrides",
    "SeatPresentation",
    "Timeline",
    "TimelineError",
    "apply_overrides",
    "compile_timeline",
    "drama_cues",
    "format_srt_time",
    "render_audio_tracks",
    "render_srt",
    "render_timeline_json",
    "showmatch_drama_cues",
]


from pkddz.show.showmatch.showmatch import compile_showmatch_timeline
from pkddz.show.showmatch.showmatch_models import (
    PlaySegment,
    ShowmatchCompileInput,
    ShowmatchTimeline,
)
from pkddz.show.showmatch.showmatch_projection import to_physical_clip

__all__ += [
    "ShowmatchCompileInput",
    "ShowmatchTimeline",
    "compile_showmatch_timeline",
    "to_physical_clip",
]

__all__ += ["PlaySegment"]
