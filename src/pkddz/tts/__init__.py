"""语音合成提供方。"""

from pkddz.tts.announcement import speech_text
from pkddz.tts.base import (
    InvalidAudioError,
    SpeechAudio,
    SynthesisError,
    TTSError,
    TTSProvider,
)
from pkddz.tts.providers.macos_say import MacOSSayProvider
from pkddz.tts.providers.seed3_provider import VolcengineSeed3Provider
from pkddz.tts.providers.wav_import import WavImportProvider
from pkddz.tts.speech_request import (
    ExpressiveTTSProvider,
    SpeechRequest,
    VoiceProfile,
    speech_fingerprint,
    supports_expression,
    synthesize_speech,
)

__all__ = [
    "ExpressiveTTSProvider",
    "InvalidAudioError",
    "MacOSSayProvider",
    "SpeechAudio",
    "SpeechRequest",
    "SynthesisError",
    "TTSError",
    "TTSProvider",
    "VoiceProfile",
    "VolcengineSeed3Provider",
    "WavImportProvider",
    "speech_fingerprint",
    "speech_text",
    "supports_expression",
    "synthesize_speech",
]
