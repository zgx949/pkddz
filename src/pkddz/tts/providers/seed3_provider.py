"""Shared Seed 3 provider: complete identity cache, dedup and bounded I/O."""

import asyncio
import time
from collections import OrderedDict
from collections.abc import Mapping
from pathlib import Path

from pkddz.tts.base import SpeechAudio, TTSError, TTSProvider, validate_speech
from pkddz.tts.providers.seed3_http import Seed3HTTP
from pkddz.tts.providers.seed3_pcm import load_cached, publish_audio
from pkddz.tts.providers.seed3_transport import (
    RequestControl,
    Seed3Error,
    Transport,
    http_transport,
)
from pkddz.tts.speech_request import (
    SpeechRequest,
    VoiceProfile,
    speech_fingerprint,
    synthesize_speech,
)

SAMPLE_RATE = 24000
CLOSE_TIMEOUT_S = 1.0


class VolcengineSeed3Provider:
    """Credentials are private, never serialized, logged or included in identity."""

    def __init__(  # noqa: PLR0913 -- explicit independent provider configuration
        self,
        audio_dir: Path,
        api_key: str,
        *,
        base_url: str = "https://voice.cn-beijing.volces.com",
        model_id: str = "doubao-seed-tts-3.0",
        sample_rate: int = 24000,
        timeout_s: float = 8.0,
        max_concurrency: int = 3,
        cache_size: int = 512,
        circuit_s: float = 30.0,
        failure_threshold: int = 3,
        transport: Transport = http_transport,
        profile_map: Mapping[str, VoiceProfile] | None = None,
        fallback_provider: TTSProvider | None = None,
    ) -> None:
        """Construct without I/O or network; only synthesize can consume transport."""
        if not api_key or any(character.isspace() for character in api_key):
            raise TTSError("Seed speech credential required")
        if min(max_concurrency, cache_size, failure_threshold) < 1:
            raise TTSError("Seed speech limits must be positive")
        if sample_rate != SAMPLE_RATE or timeout_s <= 0 or circuit_s < 0:
            raise TTSError("Seed speech configuration invalid")
        self._api_key = api_key
        self._directory = audio_dir
        self._http = Seed3HTTP(base_url, model_id, sample_rate, timeout_s, transport)
        self._profiles = dict(profile_map or {})
        self._fallback = fallback_provider
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._cache: OrderedDict[str, SpeechAudio] = OrderedDict()
        self._pending: dict[str, asyncio.Task[SpeechAudio]] = {}
        self._workers: set[asyncio.Task[bytes]] = set()
        self._controls: dict[asyncio.Task[bytes], RequestControl] = {}
        self._cache_size, self._threshold = cache_size, failure_threshold
        self._failures, self._open_until = 0, 0.0
        self._circuit_s, self._closed = circuit_s, False

    async def synthesize(self, text: str, voice_id: str) -> SpeechAudio:
        """Legacy calls inherit an explicitly configured voice profile."""
        profile = self._profiles.get(voice_id)
        request = SpeechRequest(text, voice_id)
        if profile is not None:
            request = SpeechRequest(
                text,
                voice_id,
                language_code=profile.language_code,
                instructions=profile.instructions,
                speed=profile.speed,
                pitch=profile.pitch,
            )
        return await self.synthesize_expressive(request)

    async def synthesize_expressive(self, request: SpeechRequest) -> SpeechAudio:
        """One cancelled caller cannot cancel a shared synthesis or cache publish."""
        validate_speech(request.text, request.voice_id)
        if self._closed:
            raise TTSError("Seed speech provider closed")
        key = speech_fingerprint(
            request,
            provider="volcengine_seed3",
            model_id=self._http.model_id,
            sample_rate=self._http.sample_rate,
        )
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]
        task = self._pending.get(key)
        if task is None:
            task = asyncio.create_task(self._produce(key, request))
            self._pending[key] = task
            task.add_done_callback(lambda result: self._settled(key, result))
        return await asyncio.shield(task)

    def _settled(self, key: str, task: asyncio.Task[SpeechAudio]) -> None:
        self._pending.pop(key, None)
        if not task.cancelled():
            task.exception()

    async def _produce(self, key: str, request: SpeechRequest) -> SpeechAudio:
        path = self._directory / (key + ".wav")
        audio = await asyncio.to_thread(load_cached, path)
        if audio is not None:
            return self._remember(key, audio)
        try:
            if time.monotonic() < self._open_until:
                raise Seed3Error()
            pcm = await self._request_audio(request)
            audio = await asyncio.to_thread(
                publish_audio, path, pcm, self._http.sample_rate
            )
            self._failures = 0
            return self._remember(key, audio)
        except (TTSError, TimeoutError) as error:
            self._record_failure(error)
            if self._fallback is not None and not self._closed:
                return await synthesize_speech(self._fallback, request)
            raise TTSError("Seed speech temporarily unavailable") from None

    async def _request_audio(self, request: SpeechRequest) -> bytes:
        control = RequestControl(time.monotonic() + self._http.timeout_s)
        worker = asyncio.create_task(self._remote(request, control))
        self._workers.add(worker)
        self._controls[worker] = control
        worker.add_done_callback(self._worker_settled)
        try:
            return await asyncio.wait_for(asyncio.shield(worker), self._http.timeout_s)
        except TimeoutError:
            control.cancel()
            raise Seed3Error() from None
        finally:
            if not worker.done():
                control.cancel()

    async def _remote(self, request: SpeechRequest, control: RequestControl) -> bytes:
        async with self._semaphore:
            control.remaining()
            if self._closed:
                raise Seed3Error()
            return await asyncio.to_thread(
                self._http.synthesize, request, self._api_key, control
            )

    def _worker_settled(self, task: asyncio.Task[bytes]) -> None:
        self._workers.discard(task)
        self._controls.pop(task).finish()
        if not task.cancelled():
            task.exception()

    def _record_failure(self, error: Exception) -> None:
        if time.monotonic() < self._open_until:
            return
        self._failures += 1
        configuration = isinstance(error, Seed3Error) and error.status in (401, 403)
        if configuration or self._failures >= self._threshold:
            self._open_until = time.monotonic() + self._circuit_s

    def _remember(self, key: str, audio: SpeechAudio) -> SpeechAudio:
        self._cache[key] = audio
        self._cache.move_to_end(key)
        if len(self._cache) > self._cache_size:
            self._cache.popitem(last=False)
        return audio

    async def aclose(self) -> None:
        """Abort native connections before bounded draining of owned jobs."""
        self._closed = True
        for control in tuple(self._controls.values()):
            control.cancel()
        jobs = set(self._pending.values()) | self._workers
        if jobs:
            _done, pending = await asyncio.wait(jobs, timeout=CLOSE_TIMEOUT_S)
            for task in pending:
                task.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
        self._cache.clear()
        self._api_key = ""
