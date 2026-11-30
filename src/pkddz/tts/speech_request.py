"""Independent expressive speech values and backwards compatible dispatch."""

import hashlib
import json
from dataclasses import asdict, dataclass
from typing import Protocol, runtime_checkable

from pkddz.tts.base import SpeechAudio, TTSProvider


@dataclass(frozen=True)
class SpeechRequest:
    """Clean captions and optional synthesis-only performance instructions."""

    text: str
    voice_id: str
    tagged_text: str | None = None
    language_code: str = "zh"
    instructions: tuple[str, ...] = ()
    speed: float = 1.0
    volume: float = 1.0
    pitch: int = 0
    pronunciation_tone: tuple[str, ...] = ()
    cache_version: str = "seed3-v1"


@dataclass(frozen=True)
class VoiceProfile:
    """Explicit voice identity and stable default performance."""

    voice_id: str
    language_code: str
    instructions: tuple[str, ...]
    speed: float = 1.05
    pitch: int = 0
    label: str = ""


@runtime_checkable
class ExpressiveTTSProvider(Protocol):
    """Optional capability; the original two argument protocol stays frozen."""

    async def synthesize_expressive(self, request: SpeechRequest) -> SpeechAudio:
        """Synthesize using all supplied performance parameters."""
        ...


def supports_expression(provider: object) -> bool:
    """Wrappers preserve the capability of their underlying provider."""
    enabled = getattr(provider, "expressive", None)
    if enabled is not None:
        return bool(enabled)
    return isinstance(provider, ExpressiveTTSProvider)


async def synthesize_speech(
    provider: TTSProvider, request: SpeechRequest
) -> SpeechAudio:
    """Dispatch expressive requests or give legacy providers clean readable text."""
    if isinstance(provider, ExpressiveTTSProvider):
        return await provider.synthesize_expressive(request)
    return await provider.synthesize(request.text, request.voice_id)


def speech_fingerprint(request: SpeechRequest, **identity: object) -> str:
    """Canonical complete request identity, excluding credentials."""
    document = {**identity, **asdict(request)}
    encoded = json.dumps(
        document,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
