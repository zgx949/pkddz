"""T-37 opt-in 本机 IO 边界：注入可信舞台会话，逐帧截图并原子发布 MP4。"""

import asyncio
import math
import struct
from contextlib import AbstractAsyncContextManager, suppress
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal, Protocol
from urllib.parse import parse_qs, urlsplit

from pkddz.show import Timeline, offline_render

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_HEADER_SIZE = 24
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}

# T31 flushSync commits 2D synchronously; RAF is a compositor barrier, not a timer.
# Recheck readiness on every seek: render=1 alone never establishes a Timeline.
SEEK_SCRIPT = """async ({time_ms, stage_url}) => {
  const stage = document.querySelector('main.stage-viewport');
  if (location.href !== new URL(stage_url).href ||
      stage?.dataset.mode !== 'render' || stage?.dataset.sync !== 'ready' ||
      typeof window.__seek !== 'function') throw new Error('Stage is not ready');
  window.__seek(time_ms);
  await document.fonts.ready;
  await new Promise(resolve => requestAnimationFrame(resolve));
  if (stage.dataset.sync !== 'ready') throw new Error('Stage lost readiness');
  return time_ms;
}"""


@dataclass(frozen=True)
class RenderConfig:
    """调用者显式配置路径、本机既有舞台 URL、总捕获及合成超时。

    不读取 token、环境配置或 .env，不创建服务或放宽 Origin/Host。
    timeout_s 分别限制整个舞台装配/截图阶段及 ffmpeg 阶段。
    mixed_audio 为从 t=0 对齐的本地混音；缺省明确输出无音轨视频。
    """

    browser_executable: Path
    stage_url: str
    output: Path
    ffmpeg_executable: Path
    timeout_s: float
    mixed_audio: Path | None = None

    def __post_init__(self) -> None:
        """拒绝隐式可执行路径、非本机 URL、无效时限及输出格式。"""
        _validate_url(self.stage_url)
        if not math.isfinite(self.timeout_s) or self.timeout_s <= 0:
            raise offline_render.OfflineRenderError("timeout_s 必须为正有限秒数")
        paths = (self.browser_executable, self.ffmpeg_executable, self.output)
        if any(not path.is_absolute() for path in paths):
            raise offline_render.OfflineRenderError("必须显式配置绝对路径")
        if self.output.suffix.lower() != ".mp4":
            raise offline_render.OfflineRenderError("输出必须是 MP4")
        if self.mixed_audio is not None and not self.mixed_audio.is_absolute():
            raise offline_render.OfflineRenderError("混音输入必须是本机绝对路径")


def _validate_url(value: str) -> None:
    url = urlsplit(value)
    if (
        url.scheme not in ("http", "https")
        or url.hostname not in LOCAL_HOSTS
        or url.path != "/stage"
        or url.username is not None
        or url.password is not None
        or url.fragment
        or parse_qs(url.query, keep_blank_values=True) != {"render": ["1"]}
    ):
        raise offline_render.OfflineRenderError("必须提供本机 /stage?render=1 URL")
    if url.port is None:
        raise offline_render.OfflineRenderError("舞台 URL 必须显式配置端口")


class RenderPage(Protocol):
    """可用现有浏览器能力实现的最小页面协议，无 Playwright 依赖。"""

    async def set_viewport_size(self, viewport_size: dict[str, int]) -> None:
        """设置截图视口；设备比例由截图的 CSS 像素模式固定。"""
        ...

    async def evaluate(self, expression: str, arg: dict[str, str | float]) -> object:
        """执行同步 seek 并等待渲染提交；失败须抛出异常。"""
        ...

    async def screenshot(
        self,
        *,
        type: Literal["png"],
        animations: Literal["disabled"],
        full_page: bool,
        scale: Literal["css"],
    ) -> bytes:
        """返回完整视口 PNG；禁用 CSS 动画，不采集浏览器声音。"""
        ...


class StageFactory(Protocol):
    """创建并拥有隔离会话；装配成功后才能 yield 就绪的页面。

    调用者须用既有同源 Director 的 window.open/postMessage/WS 或可信
    loader 装配传入 Timeline，确认其 game_id/rev；不能匿名抓取 Timeline、
    新增全局 setter 或将 render=1 当作已加载。整个捕获期间须保持导演暂停，
    禁止外部 playhead/camera_override 更新，以保证任意顺序 seek 的确定性。
    实现须在装配异常、超时、取消及退出时关闭全部自建页面/浏览器，
    不得关闭借用服务或他人的浏览器；此模块不自行选择浏览器工具。
    """

    def __call__(
        self,
        config: RenderConfig,
        timeline: Timeline,
    ) -> AbstractAsyncContextManager[RenderPage]:
        """按显式路径/URL 装配合法时间轴，并拥有其清理责任。"""
        ...


class Encoder(Protocol):
    """注入的合成边界；成功返回前必须写完命令指定的临时 MP4。"""

    async def __call__(self, command: tuple[str, ...], *, timeout_s: float) -> None:
        """失败应抛异常，不能伪造成功或留下活进程。"""
        ...


@dataclass(frozen=True)
class RenderResult:
    """仅在会话关闭、合成成功且输出原子发布后返回的可审计结果。"""

    output: Path
    plan: offline_render.FramePlan
    has_audio: bool


async def run_ffmpeg(command: tuple[str, ...], *, timeout_s: float) -> None:
    """无 shell 调本机 ffmpeg；失败、超时或取消均回收自有子进程。

    缺工具、非零退出及超时抛 OfflineRenderError；取消保持 CancelledError。
    不回显媒体输入、stderr 或凭证。参数须来自纯计划的 ffmpeg_command。
    """
    try:
        process = await asyncio.create_subprocess_exec(
            *command,
            shell=False,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError as error:
        raise offline_render.OfflineRenderError("无法启动本机 ffmpeg") from error
    try:
        await asyncio.wait_for(process.wait(), timeout_s)
    except TimeoutError as error:
        raise offline_render.OfflineRenderError("ffmpeg 合成超时") from error
    finally:
        await _stop(process)
    if process.returncode != 0:
        raise offline_render.OfflineRenderError(f"ffmpeg 退出码 {process.returncode}")


async def _stop(process: asyncio.subprocess.Process) -> None:
    if process.returncode is not None:
        return
    with suppress(ProcessLookupError):
        process.kill()
    await process.wait()


def _validate_files(config: RenderConfig) -> None:
    if config.output.exists() or config.output.is_symlink():
        raise FileExistsError(config.output)
    if not config.output.parent.is_dir():
        raise FileNotFoundError(config.output.parent)
    required = [config.browser_executable, config.ffmpeg_executable]
    if config.mixed_audio is not None:
        required.append(config.mixed_audio)
    for path in required:
        if not path.is_file():
            raise FileNotFoundError(path)


def _validate_png(data: bytes) -> None:
    if len(data) < PNG_HEADER_SIZE or not data.startswith(PNG_SIGNATURE):
        raise offline_render.OfflineRenderError("截图不是 PNG")
    if data[12:16] != b"IHDR" or struct.unpack(">II", data[16:24]) != (
        offline_render.WIDTH,
        offline_render.HEIGHT,
    ):
        raise offline_render.OfflineRenderError("截图必须为 1920×1080")


async def _capture(
    config: RenderConfig,
    timeline: Timeline,
    factory: StageFactory,
    workspace: Path,
) -> offline_render.FramePlan:
    plan = offline_render.FramePlan(timeline.duration_ms)
    async with asyncio.timeout(config.timeout_s):
        async with factory(config, timeline) as page:
            await page.set_viewport_size(
                {"width": offline_render.WIDTH, "height": offline_render.HEIGHT},
            )
            indices = await _frames(page, config, plan, workspace)
    offline_render.validate_frame_sequence(plan, indices)
    return plan


async def _frames(
    page: RenderPage,
    config: RenderConfig,
    plan: offline_render.FramePlan,
    workspace: Path,
) -> list[int]:
    indices: list[int] = []
    for frame_idx in range(plan.frame_count):
        time_ms = float(plan.time_ms(frame_idx))
        committed = await page.evaluate(
            SEEK_SCRIPT,
            {"time_ms": time_ms, "stage_url": config.stage_url},
        )
        if type(committed) not in (float, int) or committed != time_ms:
            raise offline_render.OfflineRenderError("seek 未确认渲染提交")
        data = await page.screenshot(
            type="png",
            animations="disabled",
            full_page=False,
            scale="css",
        )
        _validate_png(data)
        (workspace / f"frame-{frame_idx:08d}.png").write_bytes(data)
        indices.append(frame_idx)
    return indices


async def render_offline(
    timeline: Timeline,
    config: RenderConfig,
    factory: StageFactory,
    encoder: Encoder = run_ffmpeg,
) -> RenderResult:
    """捕获合法时间轴并合成 MP4；任何异常/取消均不返回成功结果。

    自有临时目录建在输出同一文件系统，关闭浏览器后才开始合成；完成后
    用排他的硬链接发布，抵抗检查后的输出碰撞。既有文件绝不覆盖。
    不自动获取时间轴、音源、凭证或浏览器；调用者负责可信 StageFactory。
    """
    _validate_files(config)
    with TemporaryDirectory(prefix=".pkddz-render-", dir=config.output.parent) as name:
        workspace = Path(name)
        plan = await _capture(config, timeline, factory, workspace)
        options = offline_render.EncodeOptions(
            config.ffmpeg_executable,
            workspace,
            config.mixed_audio,
        )
        async with asyncio.timeout(config.timeout_s):
            await encoder(
                offline_render.ffmpeg_command(plan, options), timeout_s=config.timeout_s
            )
        video = workspace / "video.mp4"
        if not video.is_file() or video.stat().st_size == 0:
            raise offline_render.OfflineRenderError("合成未产出非空 MP4")
        config.output.hardlink_to(video)
    return RenderResult(config.output, plan, config.mixed_audio is not None)
