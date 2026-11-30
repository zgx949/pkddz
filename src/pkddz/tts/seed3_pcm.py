"""Bounded mono PCM conditioning and atomic verified WAV publication."""

import array
import json
import sys
import wave
from pathlib import Path
from tempfile import TemporaryDirectory

from pkddz.tts.audio import read_audio
from pkddz.tts.base import SpeechAudio, TTSError

SILENCE_THRESHOLD = 160


def _samples(pcm: bytes) -> array.array[int]:
    if not pcm or len(pcm) % 2:
        raise TTSError("Seed speech returned invalid PCM")
    samples = array.array("h", pcm)
    if sys.byteorder != "little":
        samples.byteswap()
    return samples


def condition_pcm(pcm: bytes, sample_rate: int) -> bytes:
    """Trim only edge silence, retain 15ms padding, cap gain to a gentle 2x."""
    samples = _samples(pcm)
    audible = [
        index for index, value in enumerate(samples) if abs(value) > SILENCE_THRESHOLD
    ]
    if audible:
        padding = sample_rate * 15 // 1000
        samples = samples[max(0, audible[0] - padding) : audible[-1] + padding + 1]
    peak = max(abs(value) for value in samples)
    if peak:
        gain = min(2.0, 0.85 * 32767 / peak)
        samples = array.array("h", (round(value * gain) for value in samples))
    if sys.byteorder != "little":
        samples.byteswap()
    return samples.tobytes()


def load_cached(path: Path) -> SpeechAudio | None:
    """Verify disk hits and their matching envelope instead of trusting filenames."""
    if not path.exists():
        return None
    try:
        audio = read_audio(path)
        envelope = json.loads(audio.envelope_path.read_text(encoding="utf-8"))
        if envelope != list(audio.envelope):
            raise TTSError("Seed speech cache envelope mismatch")
        return audio
    except (OSError, ValueError):
        return None


def publish_audio(path: Path, pcm: bytes, sample_rate: int) -> SpeechAudio:
    """Validate both files in a private staging directory before atomic replaces."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".seed3-", dir=path.parent) as directory:
            staging = Path(directory) / "speech.wav"
            _write_wave(staging, condition_pcm(pcm, sample_rate), sample_rate)
            audio = read_audio(staging)
            audio.envelope_path.write_text(json.dumps(audio.envelope), encoding="utf-8")
            audio.envelope_path.replace(path.with_suffix(".env.json"))
            staging.replace(path)
        return SpeechAudio(path, audio.duration_ms, audio.envelope)
    except (OSError, ValueError, wave.Error):
        raise TTSError("Seed speech cache unavailable") from None


def _write_wave(path: Path, pcm: bytes, sample_rate: int) -> None:
    with wave.open(str(path), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(sample_rate)
        stream.writeframes(pcm)
