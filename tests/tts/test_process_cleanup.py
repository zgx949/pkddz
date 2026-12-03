"""F1：编码失败不得启动进程，启动后的失败必须回收真实替身进程。"""

import asyncio
import json
import sys

import pytest

from pkddz.tts import MacOSSayProvider, SynthesisError, TTSError
from pkddz.tts.providers.macos_say import run_say


@pytest.mark.parametrize(
    "text,voice",
    [
        (json.loads('"\\ud800"'), ""),
        (json.loads('"\\udfff"'), "test"),
        ("对三", json.loads('"\\ud800"')),
    ],
    ids=["high-surrogate-text", "low-surrogate-text", "surrogate-voice"],
)
async def test_surrogate_rejected_before_provider_io(
    audio_dir, monkeypatch, text, voice
):
    calls = []

    async def forbidden(*command, **kwargs):
        calls.append((command, kwargs))
        pytest.fail("invalid Unicode must not start a process")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", forbidden)
    cache = audio_dir / "cache"
    with pytest.raises(TTSError, match="UTF-8"):
        await MacOSSayProvider(cache).synthesize(text, voice)
    assert not calls
    assert not cache.exists()


async def test_direct_runner_encodes_before_start(monkeypatch):
    calls = []

    async def forbidden(*command, **kwargs):
        calls.append((command, kwargs))
        pytest.fail("runner must encode text before starting a process")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", forbidden)
    with pytest.raises(TTSError, match="UTF-8"):
        await run_say(("/usr/bin/say",), text="\ud800", timeout_s=3)
    assert not calls


@pytest.mark.parametrize(
    "interruption,expected",
    [
        (TimeoutError, SynthesisError),
        (asyncio.CancelledError, asyncio.CancelledError),
        (OSError, SynthesisError),
        (RuntimeError, RuntimeError),
    ],
    ids=["timeout", "cancelled", "pipe-error", "unexpected-error"],
)
async def test_started_child_reaped_and_cache_not_published(
    audio_dir, monkeypatch, interruption, expected
):
    original_spawn = asyncio.create_subprocess_exec
    children = []

    async def spawn_waiting_child(*_command, **kwargs):
        child = await original_spawn(
            sys.executable, "-c", "import sys; sys.stdin.buffer.read()", **kwargs
        )
        children.append(child)
        return child

    async def interrupt_communication(awaitable, timeout):
        assert timeout > 0
        awaitable.close()
        raise interruption

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn_waiting_child)
    monkeypatch.setattr(asyncio, "wait_for", interrupt_communication)
    try:
        with pytest.raises(expected):
            await MacOSSayProvider(audio_dir).synthesize("对三")
        assert len(children) == 1
        assert children[0].returncode == -9
        assert not list(audio_dir.iterdir())
    finally:
        await _reap_on_test_failure(children)


async def _reap_on_test_failure(children):
    for child in children:
        if child.returncode is None:
            child.kill()
        await child.communicate()
