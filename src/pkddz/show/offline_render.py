"""T-37 的纯离线渲染计划：有理帧时间、完整性及 ffmpeg 参数，无 IO。"""

from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

FPS = 30
MILLISECONDS = 1000
WIDTH = 1920
HEIGHT = 1080


class OfflineRenderError(ValueError):
    """帧计划、浏览器产物或本机合成未满足导出契约。"""


@dataclass(frozen=True)
class FramePlan:
    """冻结 30fps，先取 [0, duration_ms) 的网格，再仅取一次精确终点。

    第 n 个常规样本为 Fraction(n * 1000, 30)，不累计浮点误差。
    最后一帧单独取 duration_ms，保留仅存在于终点的正式结算；
    片段仍由 evaluate 的左闭右开规则决定，不移动片段边界。
    零时长输出一帧；非零输出 ceil(duration_ms * 30 / 1000) + 1 帧。
    视频时长严格为 frame_count / 30 秒：量化及终点最多增加不到两帧，
    不添加长时间 hold。终点样本的展示时刻是向上量化后的网格时刻。
    """

    duration_ms: int

    def __post_init__(self) -> None:
        """拒绝负数、浮点与布尔时间轴时长。"""
        if type(self.duration_ms) is not int or self.duration_ms < 0:
            raise OfflineRenderError("duration_ms 必须是非负整数")

    @property
    def frame_count(self) -> int:
        """返回包括唯一终点样本的输出帧数。"""
        return (self.duration_ms * FPS + MILLISECONDS - 1) // MILLISECONDS + 1

    @property
    def video_duration_s(self) -> Fraction:
        """返回可审计的有理视频时长，不包含任何隐式长 hold。"""
        return Fraction(self.frame_count, FPS)

    def time_ms(self, frame_idx: int) -> Fraction:
        """从独立整数帧号取样；越界、非整数帧号抛 OfflineRenderError。"""
        if type(frame_idx) is not int or not 0 <= frame_idx < self.frame_count:
            raise OfflineRenderError("frame_idx 超出计划")
        if frame_idx == self.frame_count - 1:
            return Fraction(self.duration_ms)
        return Fraction(frame_idx * MILLISECONDS, FPS)


def validate_frame_sequence(plan: FramePlan, indices: Sequence[int]) -> None:
    """合成前拒绝缺帧、多帧、重复或乱序，绝不把部分捕获当完整视频。"""
    if len(indices) != plan.frame_count:
        raise OfflineRenderError("帧数与计划不符")
    if any(type(value) is not int or value != i for i, value in enumerate(indices)):
        raise OfflineRenderError("帧必须连续且按帧号排序")


@dataclass(frozen=True)
class EncodeOptions:
    """显式本机路径；音频只能是调用者已按 t=0 对齐的混音输入。

    T-27 的 render_audio_tracks 返回分角色 WAV，不负责混音。
    调用者可先用其公开接口生成角色轨并自行混音；此处不读取或合成音源。
    mixed_audio=None 明确输出无音轨视频，不声称实现浏览器音频捕获。
    """

    executable: Path
    workspace: Path
    mixed_audio: Path | None = None


def ffmpeg_command(plan: FramePlan, options: EncodeOptions) -> tuple[str, ...]:
    """构造无 shell、禁止覆盖、固定 1080p/30fps 的 MP4 合成参数。

    输入 PNG 必须事先验证为 1920×1080；不通过缩放掩盖错误截图。
    音频从零开始，短轨补静音，长轨裁到计划视频时长；不做自动偏移同步。
    文件与进程检查由 opt-in IO 边界负责。返回参数元组，不执行命令。
    """
    command = (
        str(options.executable),
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-n",
        "-protocol_whitelist",
        "file,pipe",
        "-framerate",
        str(FPS),
        "-start_number",
        "0",
        "-i",
        str(options.workspace / "frame-%08d.png"),
    )
    return (
        *command,
        *_audio_options(options.mixed_audio),
        *_video_options(plan, options),
    )


def _audio_options(mixed_audio: Path | None) -> tuple[str, ...]:
    if mixed_audio is not None:
        return (
            "-protocol_whitelist",
            "file,pipe",
            "-i",
            str(mixed_audio),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-af",
            "apad",
            "-c:a",
            "aac",
        )
    return ("-map", "0:v:0", "-an")


def _video_options(plan: FramePlan, options: EncodeOptions) -> tuple[str, ...]:
    return (
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(FPS),
        "-frames:v",
        str(plan.frame_count),
        "-t",
        f"{float(plan.video_duration_s):.9f}",
        "-movflags",
        "+faststart",
        "-f",
        "mp4",
        str(options.workspace / "video.mp4"),
    )
