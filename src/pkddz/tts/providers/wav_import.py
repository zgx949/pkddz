"""在 TTS 磁盘边界按台词和音色导入人工准备的 PCM WAV。"""

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from pkddz.tts.base import SpeechAudio, TTSError, validate_speech
from pkddz.tts.cache import cached_audio


@dataclass(frozen=True)
class WavImportProvider:
    """用 (text, voice_id) 精确选择录音，不为不存在的配音伪造结果。

    recordings 是调用方持有的只读配置；仅缓存录音快照，不修改源文件。
    """

    cache_dir: Path
    recordings: Mapping[tuple[str, str], Path]

    async def synthesize(self, text: str, voice_id: str) -> SpeechAudio:
        """复制匹配录音到缓存并分析，缺映射/源文件/有效音频抛 TTSError。"""
        validate_speech(text, voice_id)
        try:
            source = self.recordings[(text, voice_id)].read_bytes()
        except KeyError as error:
            raise TTSError("没有匹配台词和音色的导入录音") from error
        except OSError as error:
            raise TTSError("无法读取导入录音") from error

        async def render(target: Path) -> None:
            target.write_bytes(source)

        identity = ("wav_import", voice_id, hashlib.sha256(source).hexdigest())
        return await cached_audio(self.cache_dir, text, identity, render)
