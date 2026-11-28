"""在 TTS IO 边界按文本、提供方和音色缓存已校验的音频。"""

import hashlib
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from tempfile import TemporaryDirectory

from pkddz.tts.audio import read_audio
from pkddz.tts.base import SpeechAudio, TTSError

RenderAudio = Callable[[Path], Awaitable[None]]


async def cached_audio(
    cache_dir: Path, text: str, identity: tuple[str, ...], render: RenderAudio
) -> SpeechAudio:
    """命中时校验 WAV；未命中时原子发布，IO 失败抛 TTSError。

    identity 包含提供方和音色，导入录音另含源内容哈希，避免串音或旧录音命中。
    失败、取消和无效 WAV 不会成为成功缓存；损坏的已有缓存响亮失败。
    """
    key = hashlib.sha256(json.dumps((text, *identity)).encode("utf-8")).hexdigest()
    wav_path = cache_dir / f"{key}.wav"
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        if wav_path.exists():
            return _save_envelope(read_audio(wav_path))
        return await _render_cached(wav_path, render)
    except OSError as error:
        raise TTSError("无法读写本地语音缓存") from error


async def _render_cached(wav_path: Path, render: RenderAudio) -> SpeechAudio:
    # 同一键的并发渲染各用独立临时目录，replace 防止读到半个 WAV。
    with TemporaryDirectory(prefix=".tts-", dir=wav_path.parent) as temporary:
        staging = Path(temporary) / "speech.wav"
        await render(staging)
        audio = read_audio(staging)
        _save_envelope(audio)
        audio.envelope_path.replace(wav_path.with_suffix(".env.json"))
        staging.replace(wav_path)
    return SpeechAudio(wav_path, audio.duration_ms, audio.envelope)


def _save_envelope(audio: SpeechAudio) -> SpeechAudio:
    with TemporaryDirectory(prefix=".tts-env-", dir=audio.wav_path.parent) as temporary:
        staging = Path(temporary) / "envelope.json"
        staging.write_text(json.dumps(audio.envelope), encoding="utf-8")
        staging.replace(audio.envelope_path)
    return audio
