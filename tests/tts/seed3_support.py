"""Local-only JSONL responses; no test can open a cloud transport."""

import base64
import io
import json
import threading
import time
import wave


def line(event, **values):
    return json.dumps({"event": event, **values}).encode() + b"\n"


PCM = b"\x00\x00" * 480 + b"\x10\x27\xf0\xd8" * 2400 + b"\x00\x00" * 480
READY = line("ready")
FINAL = line("final", is_final=True, reason="TTS_STREAM_FINAL_REASON_CLOSED")


def audio_line(pcm=PCM):
    return line("audio", audio=base64.b64encode(pcm).decode())


class Response:
    """Chunk boundaries are deliberately independent from JSONL boundaries."""

    def __init__(self, chunks, status=200, delay=0):
        """Save programmed chunks and HTTP metadata."""
        self.chunks = iter(chunks)
        self.status = status
        self.closed = False
        self.delay = delay

    def read(self, _size=-1):
        """Return the next programmed chunk without networking."""
        time.sleep(self.delay)
        return next(self.chunks, b"")

    def close(self):
        """Record deterministic response cleanup."""
        self.closed = True


class Transport:
    """Count total and concurrent calls and optionally hold a shared flight."""

    def __init__(self, raw=None, *, status=200, delay=0, gate=None):
        """Configure a fake response and optional deterministic blocking gate."""
        self.raw = READY + audio_line() + FINAL
        if raw is not None:
            self.raw = raw
        self.status, self.delay, self.gate = status, delay, gate
        self.requests = []
        self.active = self.maximum = 0
        self.lock = threading.Lock()

    def __call__(self, request, _timeout):
        """Return synthetic bytes without using a socket."""
        with self.lock:
            self.requests.append(request)
            self.active += 1
            self.maximum = max(self.maximum, self.active)
        if self.gate is not None:
            self.gate.wait(2)
        time.sleep(self.delay)
        with self.lock:
            self.active -= 1
        return Response([self.raw], self.status)


def pcm_wav(samples, *, rate=1000, width=2, channels=1):
    """Use a stable module name instead of pytest's overlapping conftest modules."""
    return _wave_bytes(samples, rate, width, channels)


def _wave_bytes(samples, rate, width, channels):
    return _encode_wave(_sample_bytes(samples, width), rate, width, channels)


def _sample_bytes(samples, width):
    if width == 1:
        return bytes(sample + 128 for sample in samples)
    return b"".join(sample.to_bytes(width, "little", signed=True) for sample in samples)


def _encode_wave(data, rate, width, channels):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as audio:
        audio.setnchannels(channels)
        audio.setsampwidth(width)
        audio.setframerate(rate)
        audio.writeframes(data)
    return buffer.getvalue()
