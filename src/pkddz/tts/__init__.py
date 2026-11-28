"""语音合成提供方。"""

from pkddz.tts.announcement import speech_text
from pkddz.tts.base import (
    InvalidAudioError,
    SpeechAudio,
    SynthesisError,
    TTSError,
    TTSProvider,
)
from pkddz.tts.macos_say import MacOSSayProvider
from pkddz.tts.wav_import import WavImportProvider

__all__ = [
    "InvalidAudioError",
    "MacOSSayProvider",
    "SpeechAudio",
    "SynthesisError",
    "TTSError",
    "TTSProvider",
    "WavImportProvider",
    "speech_text",
]
