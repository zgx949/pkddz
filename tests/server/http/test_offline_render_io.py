"""T-37 替身验证；真实浏览器/ffmpeg 证据独立保存在仓外。"""

import asyncio
import json
import struct
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path

import pytest

from pkddz.server.offline_render_io import (
    SEEK_SCRIPT,
    RenderConfig,
    render_offline,
    run_ffmpeg,
)
from pkddz.show import Timeline, offline_render

PNG = b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", 1920, 1080)


class Page:
    """可变替身：记录严格的 seek/提交/截图次序，不自带时钟。"""

    def __init__(self):
        """初始化页面状态。"""
        self.events = []
        self.data = PNG
        self.error = None
        self.committed = True
        self.time = None

    async def set_viewport_size(self, viewport_size):
        """记录视口设置。"""
        self.events.append(("viewport", viewport_size))

    async def evaluate(self, expression, arg):
        """显式提交指定时刻。"""
        assert expression == SEEK_SCRIPT
        self.events.append(("seek", arg["time_ms"]))
        if self.error is not None:
            raise self.error
        self.time = arg["time_ms"]
        self.events.append(("commit", self.time))
        if not self.committed:
            return None
        return self.time

    async def screenshot(self, **kwargs):
        """只截取已经提交的时刻。"""
        assert kwargs == {
            "type": "png",
            "animations": "disabled",
            "full_page": False,
            "scale": "css",
        }
        self.events.append(("screenshot", self.time))
        if isinstance(self.data, BaseException):
            raise self.data
        return self.data


class Harness:
    """拥有单个替身页面和合成器，测试清理及排他发布。"""

    def __init__(self):
        """初始化会话及编码记录。"""
        self.page = Page()
        self.closed = False
        self.command = None
        self.encode_error = None
        self.has_video = True
        self.collision = None
        self.bootstrap_error = None

    @asynccontextmanager
    async def open(self, config, timeline):
        """始终关闭自有页面。"""
        assert config.stage_url.endswith("/stage?render=1")
        assert timeline.duration_ms == 100
        try:
            if self.bootstrap_error is not None:
                raise self.bootstrap_error
            yield self.page
        finally:
            self.closed = True

    async def encode(self, command, *, timeout_s):
        """模拟成功或部分写入后的失败。"""
        assert self.closed
        assert timeout_s > 0
        self.command = command
        workspace = Path(command[-1]).parent
        assert len(list(workspace.glob("frame-*.png"))) == 4
        if self.has_video:
            Path(command[-1]).write_bytes(b"fake-video-not-real-mp4")
        if self.collision is not None:
            self.collision.write_bytes(b"user-file")
        if self.encode_error is not None:
            raise self.encode_error


@pytest.fixture
def timeline():
    source = (
        Path(__file__).parents[3] / "web/tests/timeline/fixtures/backend-samples.json"
    )
    value = json.loads(source.read_text())["zero_created"]["timeline"]
    value["duration_ms"] = 100
    value["clips"][0]["duration_ms"] = 100
    return Timeline.model_validate(value)


@pytest.fixture
def config(tmp_path):
    executable = tmp_path / "explicit-tool"
    executable.write_bytes(b"injected-not-executed")
    return RenderConfig(
        executable,
        "http://127.0.0.1:5199/stage?render=1",
        tmp_path / "render.mp4",
        executable,
        10,
    )


async def test_capture_orders_seek_commit_screenshot_then_encode(timeline, config):
    harness = Harness()
    result = await render_offline(timeline, config, harness.open, harness.encode)
    expected_times = [0.0, 100 / 3, 200 / 3, 100.0]
    assert harness.page.events[0] == ("viewport", {"width": 1920, "height": 1080})
    assert harness.page.events[1:] == _expected_events(expected_times)
    assert result.output.read_bytes() == b"fake-video-not-real-mp4"
    assert result.plan.frame_count == 4 and not result.has_audio
    assert not list(config.output.parent.glob(".pkddz-render-*"))


def _expected_events(times):
    events = []
    for time in times:
        events.extend([("seek", time), ("commit", time), ("screenshot", time)])
    return events


@pytest.mark.parametrize(
    "error", [RuntimeError("not loaded"), asyncio.CancelledError()]
)
async def test_seek_failure_or_cancel_cleans_without_encode(timeline, config, error):
    harness = Harness()
    harness.page.error = error
    with pytest.raises(type(error)):
        await render_offline(timeline, config, harness.open, harness.encode)
    assert harness.closed and harness.command is None
    assert not config.output.exists()
    assert not list(config.output.parent.glob(".pkddz-render-*"))


@pytest.mark.parametrize(
    "data", [b"", b"not-png", PNG[:16] + struct.pack(">II", 1000, 700)]
)
async def test_bad_or_wrong_size_screenshot_is_rejected(timeline, config, data):
    harness = Harness()
    harness.page.data = data
    with pytest.raises(offline_render.OfflineRenderError):
        await render_offline(timeline, config, harness.open, harness.encode)
    assert harness.closed and harness.command is None and not config.output.exists()


async def test_uncommitted_seek_is_rejected(timeline, config):
    harness = Harness()
    harness.page.committed = False
    with pytest.raises(offline_render.OfflineRenderError, match="提交"):
        await render_offline(timeline, config, harness.open, harness.encode)
    assert harness.closed and harness.command is None


@pytest.mark.parametrize("error", [RuntimeError("encode"), asyncio.CancelledError()])
async def test_partial_encode_failure_cleans_output(timeline, config, error):
    harness = Harness()
    harness.encode_error = error
    with pytest.raises(type(error)):
        await render_offline(timeline, config, harness.open, harness.encode)
    assert harness.closed and not config.output.exists()
    assert not list(config.output.parent.glob(".pkddz-render-*"))


async def test_encoder_without_artifact_cannot_succeed(timeline, config):
    harness = Harness()
    harness.has_video = False
    with pytest.raises(offline_render.OfflineRenderError, match="非空"):
        await render_offline(timeline, config, harness.open, harness.encode)
    assert not config.output.exists()


@pytest.mark.parametrize("late", [False, True])
async def test_existing_or_racing_output_is_preserved(timeline, config, *, late):
    harness = Harness()
    if late:
        harness.collision = config.output
    else:
        config.output.write_bytes(b"user-file")
    with pytest.raises(FileExistsError):
        await render_offline(timeline, config, harness.open, harness.encode)
    assert config.output.read_bytes() == b"user-file"
    assert not list(config.output.parent.glob(".pkddz-render-*"))


async def test_broken_symlink_output_is_preserved(timeline, config):
    harness = Harness()
    config.output.symlink_to(config.output.parent / "missing-user-target")
    with pytest.raises(FileExistsError):
        await render_offline(timeline, config, harness.open, harness.encode)
    assert config.output.is_symlink() and harness.command is None


@pytest.mark.parametrize(
    "field", ["browser_executable", "ffmpeg_executable", "mixed_audio"]
)
async def test_missing_explicit_tool_or_audio_fails_before_open(
    timeline, config, field
):
    harness = Harness()
    config = replace(config, **{field: config.output.parent / "missing"})
    with pytest.raises(FileNotFoundError):
        await render_offline(timeline, config, harness.open, harness.encode)
    assert not harness.closed and not config.output.exists()


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com:80/stage?render=1",
        "http://127.0.0.1:5199/stage",
        "http://127.0.0.1/stage?render=1",
        "http://user:secret@127.0.0.1:5199/stage?render=1",
        "http://127.0.0.1:5199/stage?render=1&token=x",
    ],
)
def test_only_explicit_local_render_url(config, url):
    with pytest.raises(offline_render.OfflineRenderError):
        replace(config, stage_url=url)


@pytest.mark.parametrize("timeout", [0, -1, float("inf"), float("nan")])
def test_timeout_is_finite_and_positive(config, timeout):
    with pytest.raises(offline_render.OfflineRenderError):
        replace(config, timeout_s=timeout)


class Process:
    """可取消等待的替身进程；没有真实 sleep 或外部工具。"""

    def __init__(self, returncode):
        """初始化退出状态和可控等待事件。"""
        self.returncode = returncode
        self.started = asyncio.Event()
        self.stopped = asyncio.Event()
        self.killed = False

    async def wait(self):
        """等待测试显式终止进程。"""
        self.started.set()
        if self.returncode is None:
            await self.stopped.wait()
        return self.returncode

    def kill(self):
        """模拟终止并解除等待。"""
        self.killed = True
        self.returncode = -9
        self.stopped.set()


@pytest.mark.parametrize("code", [0, 2])
async def test_default_runner_checks_exit_and_uses_no_shell(monkeypatch, code):
    process = Process(code)

    async def spawn(*command, **kwargs):
        assert command == ("/explicit/ffmpeg",)
        assert kwargs["shell"] is False
        assert kwargs["stdin"] == asyncio.subprocess.DEVNULL
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    if code:
        with pytest.raises(offline_render.OfflineRenderError, match="退出码"):
            await run_ffmpeg(("/explicit/ffmpeg",), timeout_s=1)
    else:
        await run_ffmpeg(("/explicit/ffmpeg",), timeout_s=1)
    assert not process.killed


async def test_default_runner_cancellation_kills_and_waits(monkeypatch):
    process = Process(None)

    async def spawn(*_command, **_kwargs):
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    task = asyncio.create_task(run_ffmpeg(("/explicit/ffmpeg",), timeout_s=10))
    await process.started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert process.killed and process.returncode == -9


async def test_default_runner_missing_executable():
    with pytest.raises(offline_render.OfflineRenderError, match="无法启动"):
        await run_ffmpeg(("/no-such-t37-tool/ffmpeg",), timeout_s=1)


async def test_default_runner_timeout_kills_process(monkeypatch):
    process = Process(None)

    async def spawn(*_command, **_kwargs):
        return process

    async def timeout(awaitable, _seconds):
        awaitable.close()
        raise TimeoutError

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    monkeypatch.setattr(asyncio, "wait_for", timeout)
    with pytest.raises(offline_render.OfflineRenderError, match="超时"):
        await run_ffmpeg(("/explicit/ffmpeg",), timeout_s=1)
    assert process.killed and process.returncode == -9


async def test_bootstrap_failure_closes_owned_session(timeline, config):
    harness = Harness()
    harness.bootstrap_error = RuntimeError("trusted loader failed")
    with pytest.raises(RuntimeError, match="trusted loader"):
        await render_offline(timeline, config, harness.open, harness.encode)
    assert harness.closed and harness.command is None and not config.output.exists()


async def test_screenshot_failure_cannot_encode(timeline, config):
    harness = Harness()
    harness.page.data = RuntimeError("screenshot")
    with pytest.raises(RuntimeError, match="screenshot"):
        await render_offline(timeline, config, harness.open, harness.encode)
    assert harness.closed and harness.command is None and not config.output.exists()


async def test_capture_timeout_closes_session_without_sleep(
    timeline, config, monkeypatch
):
    harness = Harness()
    actual_timeout = asyncio.timeout

    async def blocked(_expression, _arg):
        await asyncio.Event().wait()

    def expire(_seconds):
        return actual_timeout(-1)

    harness.page.evaluate = blocked
    monkeypatch.setattr(asyncio, "timeout", expire)
    with pytest.raises(TimeoutError):
        await render_offline(timeline, config, harness.open, harness.encode)
    assert harness.closed and harness.command is None and not config.output.exists()


async def test_explicit_mixed_audio_is_reflected_in_result(timeline, config):
    audio = config.output.parent / "mixed.wav"
    audio.write_bytes(b"fake-audio-not-real-wav")
    config = replace(config, mixed_audio=audio)
    harness = Harness()
    result = await render_offline(timeline, config, harness.open, harness.encode)
    assert result.has_audio and str(audio) in harness.command
