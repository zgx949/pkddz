import asyncio
import json
from pathlib import Path

import pytest
from tests.tts.seed3_support import pcm_wav

from pkddz.tts import (
    InvalidAudioError,
    MacOSSayProvider,
    SynthesisError,
    TTSError,
    TTSProvider,
    WavImportProvider,
)


class RecordingRunner:
    """记录命令参数并生成可校验的测试 WAV。"""

    def __init__(self, data=None, failure=None):
        """配置输出内容或生成后的异常。"""
        self.data = pcm_wav([0] * 20 + [16384] * 20)
        if data is not None:
            self.data = data
        self.failure = failure
        self.calls = []

    async def __call__(self, command, *, text, timeout_s):
        """模拟进程在指定路径输出短录音。"""
        self.calls.append((command, text, timeout_s))
        destination = Path(command[command.index("-o") + 1])
        destination.write_bytes(self.data)
        if self.failure is not None:
            raise self.failure


async def test_say_protocol_output_and_stdin_injection_safety(audio_dir):
    runner = RecordingRunner()
    provider: TTSProvider = MacOSSayProvider(audio_dir / "cache", runner, 7.0)
    text = "-o /tmp/evil; $(touch /tmp/evil) `whoami`\n对三"
    audio = await provider.synthesize(text, "test voice; $(false)")
    command, received_text, timeout_s = runner.calls[0]
    assert command[0] == "/usr/bin/say"
    assert "--file-format=WAVE" in command
    assert "--data-format=LEI16@22050" in command
    assert command[-2:] == ("-v", "test voice; $(false)")
    assert command[command.index("-f") + 1] == "-"
    assert text not in command
    assert received_text == text
    assert timeout_s == 7.0
    assert audio.duration_ms == 40
    assert audio.envelope == (0.0, 0.5)
    assert json.loads(audio.envelope_path.read_text()) == [0.0, 0.5]
    assert len(audio.wav_path.stem) == 64
    assert audio.wav_path.parent == audio_dir / "cache"


async def test_default_system_voice_does_not_select_a_character(audio_dir):
    runner = RecordingRunner()
    await MacOSSayProvider(audio_dir, runner).synthesize("对三")
    assert "-v" not in runner.calls[0][0]


async def test_text_hash_cache_survives_provider_recreation(audio_dir):
    runner = RecordingRunner()
    first = await MacOSSayProvider(audio_dir, runner).synthesize("对三", "test")
    second = await MacOSSayProvider(audio_dir, runner).synthesize("对三", "test")
    assert first == second
    assert len(runner.calls) == 1
    assert sorted(entry.suffix for entry in audio_dir.iterdir()) == [".json", ".wav"]


async def test_cache_isolates_text_and_configured_voices(audio_dir):
    runner = RecordingRunner()
    provider = MacOSSayProvider(audio_dir, runner)
    first = await provider.synthesize("对三", "voice-a")
    second = await provider.synthesize("对三", "voice-b")
    third = await provider.synthesize("炸弹！", "voice-a")
    assert len({first.wav_path, second.wav_path, third.wav_path}) == 3
    assert len(runner.calls) == 3


@pytest.mark.parametrize(
    "text,voice", [("", "v"), (" \n", "v"), ("\0", "v"), ("对三", "\0")]
)
async def test_invalid_input_does_not_start_process(audio_dir, text, voice):
    runner = RecordingRunner()
    with pytest.raises(TTSError):
        await MacOSSayProvider(audio_dir, runner).synthesize(text, voice)
    assert not runner.calls
    assert not list(audio_dir.iterdir())


@pytest.mark.parametrize("timeout_s", [0, -1, float("inf"), float("nan")])
def test_invalid_timeout_rejected(audio_dir, timeout_s):
    with pytest.raises(TTSError):
        MacOSSayProvider(audio_dir, timeout_s=timeout_s)


@pytest.mark.parametrize(
    "runner,error",
    [
        (RecordingRunner(data=b"invalid"), InvalidAudioError),
        (RecordingRunner(failure=SynthesisError("超时")), SynthesisError),
        (RecordingRunner(failure=asyncio.CancelledError()), asyncio.CancelledError),
    ],
    ids=["bad-output", "process-failure", "cancelled"],
)
async def test_failure_does_not_publish_cache(audio_dir, runner, error):
    with pytest.raises(error):
        await MacOSSayProvider(audio_dir, runner).synthesize("炸弹！")
    assert not list(audio_dir.iterdir())


async def test_success_without_wav_is_failure(audio_dir):
    async def no_output(command, *, text, timeout_s):
        assert command and text and timeout_s

    with pytest.raises(InvalidAudioError):
        await MacOSSayProvider(audio_dir, no_output).synthesize("对三")
    assert not list(audio_dir.iterdir())


async def test_corrupt_cache_is_not_a_success(audio_dir):
    runner = RecordingRunner()
    provider = MacOSSayProvider(audio_dir, runner)
    audio = await provider.synthesize("对三")
    audio.wav_path.write_bytes(b"broken")
    with pytest.raises(InvalidAudioError):
        await provider.synthesize("对三")
    assert len(runner.calls) == 1


async def test_missing_envelope_rebuilt_from_valid_cached_wav(audio_dir):
    runner = RecordingRunner()
    provider = MacOSSayProvider(audio_dir, runner)
    audio = await provider.synthesize("对三")
    audio.envelope_path.unlink()
    cached = await provider.synthesize("对三")
    assert cached == audio
    assert json.loads(cached.envelope_path.read_text()) == [0.0, 0.5]
    assert len(runner.calls) == 1


async def test_unwritable_cache_location_fails(audio_dir):
    blocked = audio_dir / "file"
    blocked.write_text("not a directory")
    with pytest.raises(TTSError, match="缓存"):
        await MacOSSayProvider(blocked, RecordingRunner()).synthesize("对三")


async def test_wav_import_copies_source_and_matches_voice(audio_dir):
    first_source = audio_dir / "first.wav"
    second_source = audio_dir / "second.wav"
    first_source.write_bytes(pcm_wav([0] * 40))
    second_source.write_bytes(pcm_wav([16384] * 60))
    provider: TTSProvider = WavImportProvider(
        audio_dir / "cache",
        {("对三", "a"): first_source, ("对三", "b"): second_source},
    )
    first = await provider.synthesize("对三", "a")
    second = await provider.synthesize("对三", "b")
    assert first.wav_path != first_source
    assert first.wav_path.read_bytes() == first_source.read_bytes()
    assert first.duration_ms == 40
    assert second.duration_ms == 60
    assert second.envelope == (0.5, 0.5, 0.5)
    assert await provider.synthesize("对三", "a") == first


async def test_changed_import_source_invalidates_cache(audio_dir):
    source = audio_dir / "source.wav"
    source.write_bytes(pcm_wav([0] * 20))
    provider = WavImportProvider(audio_dir / "cache", {("对三", "a"): source})
    first = await provider.synthesize("对三", "a")
    source.write_bytes(pcm_wav([16384] * 40))
    second = await provider.synthesize("对三", "a")
    assert first.wav_path != second.wav_path
    assert second.duration_ms == 40


@pytest.mark.parametrize("source_type", ["no-mapping", "no-file", "bad-wav"])
async def test_wav_import_failure_feedback(audio_dir, source_type):
    source = audio_dir / "source.wav"
    recordings = {("对三", "a"): source}
    if source_type == "no-mapping":
        recordings = {}
    if source_type == "bad-wav":
        source.write_bytes(b"not audio")
    provider = WavImportProvider(audio_dir / "cache", recordings)
    with pytest.raises(TTSError):
        await provider.synthesize("对三", "a")
    assert not list((audio_dir / "cache").glob("*.wav"))


async def test_provider_namespaces_do_not_collide(audio_dir):
    source = audio_dir / "source.wav"
    source.write_bytes(pcm_wav([0] * 40))
    imported = await WavImportProvider(
        audio_dir / "cache", {("对三", "a"): source}
    ).synthesize("对三", "a")
    spoken = await MacOSSayProvider(audio_dir / "cache", RecordingRunner()).synthesize(
        "对三", "a"
    )
    assert imported.wav_path != spoken.wav_path
