"""show 的私有语音绑定：只消费注入的 TTS，不读取磁盘或比赛时钟。"""

from dataclasses import dataclass

from pkddz.engine import ActionPlayed
from pkddz.tts import SpeechAudio, TTSError, TTSProvider, speech_text


@dataclass(frozen=True)
class SpeechCue:
    """同一台词的音频和字幕共用时长、缓存及包络绑定。"""

    text: str
    audio: SpeechAudio

    @property
    def source(self) -> str:
        """返回 05 §4.2 的本机媒体 URL，不暴露文件系统路径。"""
        return f"/media/audio/{self.audio.wav_path.name}"

    @property
    def envelope(self) -> str:
        """返回与同一 WAV 同名的 20ms 包络 URL。"""
        return f"/media/audio/{self.audio.envelope_path.name}"


async def resolve_speech(
    event: ActionPlayed, provider: TTSProvider, voice_id: str
) -> SpeechCue:
    """按 T26 契约生成台词/系统报牌，原样传播提供方的 TTSError。

    provider 负责文件存在性及 PCM/包络校验；show 不做磁盘 IO。
    对自定义提供方返回的不合法媒体标识或时长显式报错，不伪造静音。
    """
    move = event.payload.move
    text = speech_text(event.payload.taunt, kind=move.kind, text=move.text)
    audio = await provider.synthesize(text, voice_id)
    _validate_binding(audio)
    return SpeechCue(text, audio)


def _validate_binding(audio: SpeechAudio) -> None:
    name = audio.wav_path
    if name.suffix != ".wav" or not name.stem:
        raise TTSError("时间轴音频必须是哈希命名的 WAV 缓存")
    if any(character not in "0123456789abcdef" for character in name.stem):
        raise TTSError("媒体标识必须是小写十六进制哈希")
    if type(audio.duration_ms) is not int or audio.duration_ms <= 0:
        raise TTSError("时间轴音频必须有正整数毫秒时长")
