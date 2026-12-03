import asyncio

import pytest

from pkddz.tts.base import SynthesisError
from pkddz.tts.providers.macos_say import run_say


class FakeProcess:
    """保存进程状态以核对超时和取消时的回收。"""

    def __init__(self, returncode=0):
        """配置模拟退出码。"""
        self.returncode = returncode
        self.inputs = []
        self.killed = False

    async def communicate(self, data=None):
        """记录标准输入，返回空的已重定向输出。"""
        self.inputs.append(data)
        return None, None

    def kill(self):
        """记录终止并更新模拟退出码。"""
        self.killed = True
        self.returncode = -9


async def test_process_uses_exec_and_utf8_stdin(monkeypatch):
    process = FakeProcess()
    calls = []

    async def spawn(*command, **kwargs):
        calls.append((command, kwargs))
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    await run_say(("/usr/bin/say", "-f", "-"), text="对三", timeout_s=3)
    assert calls == [
        (
            ("/usr/bin/say", "-f", "-"),
            {
                "stdin": asyncio.subprocess.PIPE,
                "stdout": asyncio.subprocess.DEVNULL,
                "stderr": asyncio.subprocess.DEVNULL,
            },
        )
    ]
    assert process.inputs == ["对三".encode()]
    assert not process.killed


@pytest.mark.parametrize("error", [FileNotFoundError(), PermissionError()])
async def test_no_say_or_launch_permission_is_domain_failure(monkeypatch, error):
    async def spawn(*_command, **_kwargs):
        raise error

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    with pytest.raises(SynthesisError, match="无法启动"):
        await run_say(("/usr/bin/say",), text="对三", timeout_s=3)


async def test_nonzero_exit_is_failure(monkeypatch):
    async def spawn(*_command, **_kwargs):
        return FakeProcess(returncode=17)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    with pytest.raises(SynthesisError, match="退出码 17"):
        await run_say(("/usr/bin/say",), text="不能回显的台词", timeout_s=3)


@pytest.mark.parametrize(
    "interruption,expected",
    [(TimeoutError, SynthesisError), (asyncio.CancelledError, asyncio.CancelledError)],
)
async def test_timeout_and_cancellation_kill_and_reap(
    monkeypatch, interruption, expected
):
    process = FakeProcess(returncode=None)

    async def spawn(*_command, **_kwargs):
        return process

    async def interrupted(awaitable, timeout):
        assert timeout == 3
        awaitable.close()
        raise interruption

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    monkeypatch.setattr(asyncio, "wait_for", interrupted)
    with pytest.raises(expected):
        await run_say(("/usr/bin/say",), text="对三", timeout_s=3)
    assert process.killed
    assert process.inputs == [None]
