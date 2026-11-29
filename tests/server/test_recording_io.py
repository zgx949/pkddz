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


class FakePipe(asyncio.ReadTransport):
    """只模拟本次拥有的读端关闭回调。"""

    def __init__(self, owner, fd):
        """绑定明确的所属进程与读端。"""
        self.owner = owner
        self.fd = fd

    def close(self):
        """关闭而无需写端 EOF。"""
        self.owner.closed_pipes.add(self.fd)
        self.owner.protocol.pipe_connection_lost(self.fd, None)


class FakeProcess(asyncio.SubprocessTransport):
    """公开 transport/protocol 替身；kill 不产生 EOF，迫使产品显式关闭读端。"""

    def __init__(self, *, is_blocked=False, output=b"{}", has_pipe_error=False):
        """创建可观察的管道与回收计数。"""
        self.protocol = None
        self.returncode = None
        self.kills = 0
        self.exits = 0
        self.closed_pipes = set()
        self.output = output
        self.is_blocked = is_blocked
        self.has_pipe_error = has_pipe_error
        self.pipes = {fd: FakePipe(self, fd) for fd in (1, 2)}
        self.closing = asyncio.Event()
        self.has_delayed_close = False

    def start(self, protocol):
        """按公开回调交付管道数据与直接子进程退出。"""
        self.protocol = protocol
        protocol.connection_made(self)
        if self.has_pipe_error:
            protocol.pipe_connection_lost(1, OSError("/sensitive/pipe"))
            return
        if not self.is_blocked:
            protocol.pipe_data_received(1, self.output)
            protocol.pipe_data_received(2, b"/sensitive/error discarded")
            self.finish_pipes()
            self.returncode = 0
            self.exit()

    def finish_pipes(self):
        """正常路径独立发送两条 EOF。"""
        for fd in (1, 2):
            self.protocol.pipe_connection_lost(fd, None)

    def get_returncode(self):
        """返回直接子进程的状态。"""
        return self.returncode

    def get_pipe_transport(self, fd):
        """返回此次拥有的公开读端 transport。"""
        return self.pipes[fd]

    def kill(self):
        """终止直接子进程，写端 EOF 仍未到达。"""
        self.kills += 1
        self.returncode = -9
        self.exit()

    def exit(self):
        """记录真实协议要求的退出确认。"""
        self.exits += 1
        self.protocol.process_exited()

    def close(self):
        """支持延迟关闭回调以测试收尾期间取消。"""
        assert self.closed_pipes == {1, 2}
        self.closing.set()
        if not self.has_delayed_close:
            self.protocol.connection_lost(None)


def install_process(monkeypatch, process, calls, created=None):
    async def create(factory, *command, **kwargs):
        calls.append((command, kwargs))
        protocol = factory()
        process.start(protocol)
        if created is not None:
            created.set()
        return process, protocol

    monkeypatch.setattr(asyncio.get_running_loop(), "subprocess_exec", create)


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
    assert process.exits >= 1
    assert process.closed_pipes == {1, 2}
    assert process.kills == 0


async def test_spawn_failure_hides_original_os_error(monkeypatch):
    async def create(*_command, **_kwargs):
        raise FileNotFoundError("/sensitive/tool")

    monkeypatch.setattr(asyncio.get_running_loop(), "subprocess_exec", create)
    with pytest.raises(recording_check.RecordingCheckError, match="启动") as error:
        await recording_io.run_ffprobe(("fake",), timeout_seconds=1)
    assert "/sensitive" not in "".join(traceback.format_exception(error.value))


async def test_timeout_kills_and_reaps_without_sleep(monkeypatch):
    process = FakeProcess(is_blocked=True)
    install_process(monkeypatch, process, [])

    async def wait(awaitable, timeout):
        if timeout == 1:
            awaitable.cancel()
            raise TimeoutError("/sensitive/timeout")
        return await awaitable

    monkeypatch.setattr(recording_io.asyncio, "wait_for", wait)
    with pytest.raises(recording_check.RecordingCheckError, match="超时"):
        await recording_io.run_ffprobe(("fake",), timeout_seconds=1)
    assert (process.kills, process.exits) == (1, 1)
    assert process.closed_pipes == {1, 2}


async def test_cancellation_kills_and_reaps(monkeypatch):
    process = FakeProcess(is_blocked=True)
    created = asyncio.Event()
    install_process(monkeypatch, process, [], created)
    task = asyncio.create_task(recording_io.run_ffprobe(("fake",), timeout_seconds=1))
    await created.wait()
    task.cancel()
    with pytest.raises(recording_check.RecordingCheckError, match="取消"):
        await task
    assert (process.kills, process.exits) == (1, 1)
    assert process.closed_pipes == {1, 2}


async def test_pipe_error_reaps_and_does_not_leak(monkeypatch):
    process = FakeProcess(is_blocked=True, has_pipe_error=True)
    install_process(monkeypatch, process, [])
    with pytest.raises(recording_check.RecordingCheckError, match="通信") as error:
        await recording_io.run_ffprobe(("fake",), timeout_seconds=1)
    assert (process.kills, process.exits) == (1, 1)
    assert process.closed_pipes == {1, 2}
    assert "/sensitive" not in "".join(traceback.format_exception(error.value))


async def test_oversize_output_is_bounded_and_reaped(monkeypatch):
    monkeypatch.setattr(recording_check, "MAX_JSON_CHARACTERS", 10)
    process = FakeProcess(output=b"x" * 11)
    install_process(monkeypatch, process, [])
    with pytest.raises(recording_check.RecordingCheckError, match="超出范围"):
        await recording_io.run_ffprobe(("fake",), timeout_seconds=1)
    assert process.exits == 1
    assert process.closed_pipes == {1, 2}


async def test_lifecycle_cancellation_during_cleanup_waits_for_closed(monkeypatch):
    process = FakeProcess()
    process.has_delayed_close = True
    install_process(monkeypatch, process, [])
    task = asyncio.create_task(recording_io.run_ffprobe(("fake",), timeout_seconds=1))
    await process.closing.wait()
    task.cancel()
    process.protocol.connection_lost(None)
    with pytest.raises(recording_check.RecordingCheckError, match="取消"):
        await task
    assert process.exits == 1 and process.closed_pipes == {1, 2}


async def test_lifecycle_cleanup_failure_overrides_primary_timeout(monkeypatch):
    process = FakeProcess(is_blocked=True)
    process.has_delayed_close = True
    install_process(monkeypatch, process, [])

    async def wait(awaitable, _timeout):
        awaitable.cancel()
        raise TimeoutError("/sensitive/timeout")

    monkeypatch.setattr(recording_io.asyncio, "wait_for", wait)
    with pytest.raises(recording_check.RecordingCheckError, match="回收失败"):
        await recording_io.run_ffprobe(("fake",), timeout_seconds=1)
    assert process.exits == 1 and process.closed_pipes == {1, 2}


async def test_lifecycle_success_requires_both_eof_and_direct_exit(monkeypatch):
    process = FakeProcess(is_blocked=True)
    created = asyncio.Event()
    install_process(monkeypatch, process, [], created)
    task = asyncio.create_task(recording_io.run_ffprobe(("fake",), timeout_seconds=1))
    await created.wait()
    process.returncode = 0
    process.exit()
    assert not process.protocol.finished.done()
    process.protocol.pipe_connection_lost(1, None)
    assert not process.protocol.finished.done()
    process.protocol.pipe_connection_lost(2, None)
    assert await task == recording_io.ProbeOutput(0, b"")
    assert process.closed_pipes == {1, 2}
