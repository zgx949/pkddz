import asyncio
import json
import sys
import traceback

import pytest

from pkddz.server import recording_io
from pkddz.show import recording_check


@pytest.fixture
def request_file(tmp_path, monkeypatch):
    media = tmp_path / "private ; $(touch synthetic).mp4"
    media.write_bytes(b"fake media: runner injected")
    monkeypatch.setattr(recording_io.shutil, "which", lambda _name: sys.executable)
    return recording_io.ProbeRequest(media, recording_check.RecordingExpectation(1, 0))


async def test_injected_complete_json_returns_immutable_metadata(request_file):
    payload = {
        "streams": [
            {
                "index": 0,
                "codec_type": "video",
                "width": 1920,
                "height": 1080,
                "r_frame_rate": "30/1",
                "avg_frame_rate": "30/1",
                "time_base": "1/30",
                "nb_read_frames": "30",
            },
            {"index": 1, "codec_type": "audio"},
        ],
        "format": {"duration": "1"},
        "frames": [
            {
                "media_type": "video",
                "stream_index": 0,
                "best_effort_timestamp": index * 1000,
                "pkt_duration": 1000,
            }
            for index in range(30)
        ],
    }
    payload["streams"][0]["time_base"] = "1/30000"

    async def runner(_command, *, timeout_seconds):
        assert timeout_seconds == 120
        return recording_io.ProbeOutput(0, json.dumps(payload).encode())

    result = await recording_io.check_recording(request_file, runner=runner)
    assert result.video_frames == 30 and result.audio_tracks == 1
    assert result.manual_review


@pytest.mark.parametrize("payload", [b"{", b"\xff", b"{}"])
async def test_runner_injection_preserves_argv_and_rejects_bad_output(
    request_file, payload
):
    calls = []

    async def runner(command, *, timeout_seconds):
        calls.append((command, timeout_seconds))
        return recording_io.ProbeOutput(0, payload)

    with pytest.raises(recording_check.RecordingCheckError):
        await recording_io.check_recording(request_file, runner=runner)
    assert calls[0][0][-1] == str(request_file.media_path.resolve())
    assert calls[0][1] == 120


@pytest.mark.parametrize("code", [1, -9, True, None])
async def test_failed_exit_refused_before_parsing(request_file, code):
    async def runner(_command, *, timeout_seconds):
        assert timeout_seconds == 120
        return recording_io.ProbeOutput(code, b"/private/synthetic-secret")

    with pytest.raises(recording_check.RecordingCheckError, match="退出") as error:
        await recording_io.check_recording(request_file, runner=runner)
    assert "private" not in str(error.value)


@pytest.mark.parametrize("exception", [OSError, TimeoutError])
async def test_runner_os_errors_are_static(request_file, exception):
    async def runner(_command, *, timeout_seconds):
        assert timeout_seconds == 120
        raise exception("/sensitive/synthetic-only")

    with pytest.raises(recording_check.RecordingCheckError) as error:
        await recording_io.check_recording(request_file, runner=runner)
    assert "/sensitive" not in "".join(traceback.format_exception(error.value))


@pytest.mark.parametrize("kind", ["missing", "directory", "tool"])
async def test_missing_file_or_tool_static(request_file, monkeypatch, kind):
    if kind == "missing":
        request_file.media_path.unlink()
    if kind == "directory":
        request_file.media_path.unlink()
        request_file.media_path.mkdir()
    if kind == "tool":
        monkeypatch.setattr(recording_io.shutil, "which", lambda _name: None)
    with pytest.raises(recording_check.RecordingCheckError) as error:
        await recording_io.check_recording(request_file)
    assert str(request_file.media_path) not in str(error.value)


@pytest.mark.parametrize(
    "timeout", [True, False, "1", 0, -1, float("nan"), float("inf"), 3601, 10**1000]
)
async def test_invalid_timeout_before_spawn(request_file, timeout):
    request = recording_io.ProbeRequest(
        request_file.media_path, request_file.expectation, timeout
    )
    with pytest.raises(recording_check.RecordingCheckError, match="超时配置"):
        await recording_io.check_recording(request)


class FakeProcess:
    """有真实异步管道的替身；kill/wait 可观察，不创建 OS 进程。"""

    def __init__(self, *, is_blocked=False, output=b"{}", has_pipe_error=False):
        """创建可观察的管道与回收计数。"""
        self.stdout = asyncio.StreamReader()
        self.stderr = asyncio.StreamReader()
        self.returncode = None
        self.kills = 0
        self.waits = 0
        if not is_blocked:
            self.stdout.feed_data(output)
            self.stdout.feed_eof()
            self.stderr.feed_data(b"/sensitive/error discarded")
            self.stderr.feed_eof()
            self.returncode = 0
        if has_pipe_error:
            self.stdout.set_exception(OSError("/sensitive/pipe"))

    def kill(self):
        """记录终止并使 wait 返回。"""
        self.kills += 1
        self.returncode = -9
        self.stdout.feed_eof()
        self.stderr.feed_eof()

    async def wait(self):
        """记录回收。"""
        self.waits += 1
        assert self.returncode is not None
        return self.returncode


def install_process(monkeypatch, process, calls, created=None):
    async def create(*command, **kwargs):
        calls.append((command, kwargs))
        if created is not None:
            created.set()
        return process

    monkeypatch.setattr(recording_io.asyncio, "create_subprocess_exec", create)


async def test_default_runner_is_no_shell_devnull_pipes_and_reaps(monkeypatch):
    calls = []
    process = FakeProcess(output=b'{"ok":true}')
    install_process(monkeypatch, process, calls)
    command = ("/bin/fake-probe", "/private ; $(echo x).mp4")
    result = await recording_io.run_ffprobe(command, timeout_seconds=1)
    assert result == recording_io.ProbeOutput(0, b'{"ok":true}')
    assert calls == [
        (
            command,
            {
                "stdin": asyncio.subprocess.DEVNULL,
                "stdout": asyncio.subprocess.PIPE,
                "stderr": asyncio.subprocess.PIPE,
            },
        )
    ]
    assert process.waits >= 1
    assert process.kills == 0


async def test_spawn_failure_hides_original_os_error(monkeypatch):
    async def create(*_command, **_kwargs):
        raise FileNotFoundError("/sensitive/tool")

    monkeypatch.setattr(recording_io.asyncio, "create_subprocess_exec", create)
    with pytest.raises(recording_check.RecordingCheckError, match="启动") as error:
        await recording_io.run_ffprobe(("fake",), timeout_seconds=1)
    assert "/sensitive" not in "".join(traceback.format_exception(error.value))


async def test_timeout_kills_and_reaps_without_sleep(monkeypatch):
    process = FakeProcess(is_blocked=True)
    install_process(monkeypatch, process, [])

    async def wait(awaitable, timeout):
        if timeout == 1:
            awaitable.close()
            raise TimeoutError("/sensitive/timeout")
        return await awaitable

    monkeypatch.setattr(recording_io.asyncio, "wait_for", wait)
    with pytest.raises(recording_check.RecordingCheckError, match="超时"):
        await recording_io.run_ffprobe(("fake",), timeout_seconds=1)
    assert (process.kills, process.waits) == (1, 1)


async def test_cancellation_kills_and_reaps(monkeypatch):
    process = FakeProcess(is_blocked=True)
    created = asyncio.Event()
    install_process(monkeypatch, process, [], created)
    task = asyncio.create_task(recording_io.run_ffprobe(("fake",), timeout_seconds=1))
    await created.wait()
    task.cancel()
    with pytest.raises(recording_check.RecordingCheckError, match="取消"):
        await task
    assert (process.kills, process.waits) == (1, 1)


async def test_pipe_error_reaps_and_does_not_leak(monkeypatch):
    process = FakeProcess(is_blocked=True, has_pipe_error=True)
    install_process(monkeypatch, process, [])
    with pytest.raises(recording_check.RecordingCheckError, match="通信") as error:
        await recording_io.run_ffprobe(("fake",), timeout_seconds=1)
    assert (process.kills, process.waits) == (1, 1)
    assert "/sensitive" not in "".join(traceback.format_exception(error.value))


async def test_oversize_output_is_bounded_and_reaped(monkeypatch):
    monkeypatch.setattr(recording_check, "MAX_JSON_CHARACTERS", 10)
    process = FakeProcess(output=b"x" * 11)
    install_process(monkeypatch, process, [])
    with pytest.raises(recording_check.RecordingCheckError, match="超出范围"):
        await recording_io.run_ffprobe(("fake",), timeout_seconds=1)
    assert process.waits == 1
