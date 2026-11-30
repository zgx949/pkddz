"""Standard library Seed 3 HTTP JSONL transport, with redacted failures."""

import base64
import binascii
import json
import time
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from email.message import Message
from http import HTTPStatus
from typing import NoReturn, Protocol, cast
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from pkddz.tts.base import TTSError, validate_speech
from pkddz.tts.speech_request import SpeechRequest

MAX_AUDIO_BYTES = 4 * 1024 * 1024
MAX_LINE_BYTES = 1024 * 1024


class Seed3Error(TTSError):
    """Safe classification only; raw transport errors must never escape."""

    def __init__(self, status: int = 0) -> None:
        """Keep only a numeric HTTP classification, never a raw response."""
        super().__init__("Seed speech temporarily unavailable")
        self.status = status


class StreamResponse(Protocol):
    """Injectable synchronous response; close is guaranteed on every exit."""

    status: int

    def read(self, size: int = -1) -> bytes:
        """Read the next bounded byte chunk."""
        ...

    def close(self) -> None:
        """Release the response on success, failure or cancellation."""
        ...


type Transport = Callable[[Request, float], StreamResponse]


class _NoRedirect(HTTPRedirectHandler):
    def http_error_302(
        self,
        req: Request,
        fp: object,
        code: int,
        msg: str,
        headers: Message,
    ) -> NoReturn:
        del req, fp, msg, headers
        raise Seed3Error(code)

    http_error_301 = http_error_302
    http_error_303 = http_error_302
    http_error_307 = http_error_302
    http_error_308 = http_error_302


def http_transport(request: Request, timeout_s: float) -> StreamResponse:
    """Open one bounded request; redirects cannot forward a credential elsewhere."""
    _validate_url(request.full_url)
    return cast(
        StreamResponse, build_opener(_NoRedirect()).open(request, timeout=timeout_s)
    )


def _validate_url(url: str) -> None:
    parsed = urlsplit(url)
    local = parsed.hostname in ("localhost", "127.0.0.1", "::1")
    if parsed.scheme != "https" and not (parsed.scheme == "http" and local):
        raise Seed3Error()
    if not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
        raise Seed3Error()


@dataclass(frozen=True)
class Seed3HTTP:
    """Non-secret immutable HTTP settings; callers supply credentials per call."""

    base_url: str = "https://voice.cn-beijing.volces.com"
    model_id: str = "doubao-seed-tts-3.0"
    sample_rate: int = 24000
    timeout_s: float = 8.0
    transport: Transport = http_transport

    def synthesize(self, speech: SpeechRequest, api_key: str) -> bytes:
        """Consume JSONL in a worker thread with a total wall-clock deadline."""
        validate_speech(speech.text, speech.voice_id)
        request = self._request(speech, api_key)
        deadline = time.monotonic() + self.timeout_s
        response = None
        try:
            response = self.transport(request, self.timeout_s)
            if response.status != HTTPStatus.OK:
                raise Seed3Error(response.status)
            return _parse(_lines(response, deadline), deadline)
        except HTTPError as error:
            error.close()
            raise Seed3Error(error.code) from None
        except Seed3Error:
            raise
        except Exception:  # noqa: BLE001 -- redact untrusted transport exceptions
            raise Seed3Error() from None
        finally:
            if response is not None:
                _close(response)

    def _request(self, speech: SpeechRequest, api_key: str) -> Request:
        body: dict[str, object] = {
            "text": speech.tagged_text or speech.text,
            "model_id": self.model_id,
            "language_code": speech.language_code,
            "output_format": {"format": "pcm", "sample_rate": self.sample_rate},
            "voice_settings": {
                "speed": speech.speed,
                "volume": speech.volume,
                "pitch": speech.pitch,
                "instructions": list(speech.instructions),
            },
        }
        if speech.pronunciation_tone:
            body["pronunciation_dictionary"] = {"tone": list(speech.pronunciation_tone)}
        url = self.base_url.rstrip("/") + "/api/v3/text-to-speech/"
        url += quote(speech.voice_id, safe="") + "/streaming"
        _validate_url(url)
        return Request(  # noqa: S310 -- validated HTTPS or loopback HTTP only
            url,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={
                "X-Api-Key": api_key,
                "Content-Type": "application/json",
                "X-Request-Id": str(uuid.uuid4()),
            },
            method="POST",
        )


def _lines(response: StreamResponse, deadline: float) -> Iterable[bytes]:
    pending = b""
    while True:
        _check_time(deadline)
        chunk = response.read(8192)
        _check_time(deadline)
        if not chunk:
            break
        pending += chunk
        parts = pending.split(b"\n")
        pending = parts.pop()
        yield from _bounded_lines(parts)
        if len(pending) > MAX_LINE_BYTES:
            raise Seed3Error()
    if pending.strip():
        yield from _bounded_lines((pending,))


def _bounded_lines(lines: Iterable[bytes]) -> Iterable[bytes]:
    for line in lines:
        if len(line) > MAX_LINE_BYTES:
            raise Seed3Error()
        if line.strip():
            yield line


def _check_time(deadline: float) -> None:
    if time.monotonic() >= deadline:
        raise Seed3Error()


def _parse(lines: Iterable[bytes], deadline: float) -> bytes:
    state = _StreamState()
    for line in lines:
        _check_time(deadline)
        state.consume(json.loads(line))
    if not state.ready or not state.final or not state.pcm or len(state.pcm) % 2:
        raise Seed3Error()
    return bytes(state.pcm)


class _StreamState:
    def __init__(self) -> None:
        self.ready = False
        self.final = False
        self.pcm = bytearray()

    def consume(self, item: object) -> None:
        if not isinstance(item, dict) or self.final:
            raise Seed3Error()
        event = item.get("event")
        if event == "ready":
            self.ready = True
        elif event == "audio":
            self.add_audio(item.get("audio"))
        elif event == "error":
            raise Seed3Error()
        elif event == "final":
            self.final = item.get("reason") == "TTS_STREAM_FINAL_REASON_CLOSED"
            if not self.final:
                raise Seed3Error()

    def add_audio(self, value: object) -> None:
        if not self.ready:
            raise Seed3Error()
        self.pcm.extend(_decode(value))
        if len(self.pcm) > MAX_AUDIO_BYTES:
            raise Seed3Error()


def _close(response: StreamResponse) -> None:
    try:
        response.close()
    except Exception:  # noqa: BLE001 -- close must never expose raw credentials
        raise Seed3Error() from None


def _decode(value: object) -> bytes:
    if not isinstance(value, str):
        raise Seed3Error()
    try:
        return base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error):
        raise Seed3Error() from None
