import asyncio
import json
import threading
import wave
from dataclasses import replace
from urllib.error import HTTPError

import pytest
from tests.tts.seed3_support import (
    FINAL,
    PCM,
    READY,
    Response,
    Transport,
    audio_line,
    line,
)

from pkddz.tts import SpeechRequest, TTSError, VoiceProfile, VolcengineSeed3Provider
from pkddz.tts.providers.seed3_http import MAX_AUDIO_BYTES, MAX_LINE_BYTES, Seed3HTTP
from pkddz.tts.speech_request import speech_fingerprint, synthesize_speech

KEY = "synthetic-seed3-not-a-real-key"
REQUEST = SpeechRequest(
    "对勾", "voice /中文", "[confident]对勾", pronunciation_tone=("勾/(gou1)",)
)


def test_jsonl_arbitrary_chunk_boundaries_and_request_body():
    raw = READY + audio_line(PCM[:40]) + audio_line(PCM[40:]) + FINAL
    chunks = [raw[:7], raw[7:11], raw[11:93], raw[93:]]
    response = Response(chunks)
    requests = []

    def transport(request, _timeout):
        requests.append(request)
        return response

    assert Seed3HTTP(transport=transport).synthesize(REQUEST, KEY) == PCM
    assert response.closed
    request = requests[0]
    assert request.full_url.endswith("voice%20%2F%E4%B8%AD%E6%96%87/streaming")
    assert request.get_header("X-api-key") == KEY
    assert len(request.get_header("X-request-id")) == 36
    body = json.loads(request.data)
    assert body["model_id"] == "doubao-seed-tts-3.0"
    assert body["text"] == REQUEST.tagged_text
    assert body["output_format"] == {"format": "pcm", "sample_rate": 24000}
    assert body["pronunciation_dictionary"] == {"tone": ["勾/(gou1)"]}


@pytest.mark.parametrize(
    "raw",
    [
        READY + audio_line(),
        READY + FINAL,
        READY + audio_line(b"x") + FINAL,
        READY + line("error", error={"message": KEY}),
        READY + line("audio", audio="!!!!") + FINAL,
        READY + audio_line() + line("final", reason="wrong"),
        audio_line() + FINAL,
        b"broken\n",
        b"[]\n",
        b"x" * (MAX_LINE_BYTES + 1),
    ],
)
def test_stream_failures_are_safe_and_close(raw):
    response = Response([raw])
    with pytest.raises(TTSError) as result:
        Seed3HTTP(transport=lambda _r, _t: response).synthesize(REQUEST, KEY)
    assert KEY not in str(result.value)
    assert KEY not in repr(result.value)
    assert response.closed


@pytest.mark.parametrize("status", [401, 403, 429, 500, 502, 503])
async def test_http_failures_do_not_publish_or_leak(tmp_path, status, caplog):
    provider = VolcengineSeed3Provider(
        tmp_path, KEY, transport=Transport(status=status)
    )
    with pytest.raises(TTSError) as result:
        await provider.synthesize_expressive(REQUEST)
    assert not list(tmp_path.glob("*.wav"))
    assert KEY not in str(provider) + repr(provider) + str(result.value) + caplog.text
    await provider.aclose()


async def test_same_key_dedup_cancel_and_disk_cache(tmp_path):
    gate = threading.Event()
    transport = Transport(gate=gate)
    provider = VolcengineSeed3Provider(tmp_path, KEY, transport=transport)
    first = asyncio.create_task(provider.synthesize_expressive(REQUEST))
    second = asyncio.create_task(provider.synthesize_expressive(REQUEST))
    await asyncio.sleep(0.02)
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    gate.set()
    audio = await second
    assert len(transport.requests) == 1
    assert len(audio.wav_path.stem) == 64 and audio.envelope_path.exists()
    with wave.open(str(audio.wav_path)) as stream:
        assert (
            stream.getnchannels(),
            stream.getsampwidth(),
            stream.getframerate(),
        ) == (1, 2, 24000)
    assert await provider.synthesize_expressive(REQUEST) is audio
    await provider.aclose()
    other = VolcengineSeed3Provider(
        tmp_path, "different-synthetic-key", transport=transport
    )
    assert await other.synthesize_expressive(REQUEST) == audio
    assert len(transport.requests) == 1
    await other.aclose()


@pytest.mark.parametrize(
    "changes",
    [
        {"text": "对尖"},
        {"tagged_text": "[angry]对勾"},
        {"voice_id": "another"},
        {"language_code": "yue"},
        {"instructions": ("爽朗",)},
        {"speed": 1.1},
        {"volume": 1.1},
        {"pitch": 1},
        {"pronunciation_tone": ()},
        {"cache_version": "seed3-v2"},
    ],
)
async def test_complete_identity_isolation(tmp_path, changes):
    transport = Transport()
    provider = VolcengineSeed3Provider(tmp_path, KEY, transport=transport)
    first = await provider.synthesize_expressive(REQUEST)
    second = await provider.synthesize_expressive(replace(REQUEST, **changes))
    assert first.wav_path != second.wav_path
    assert len(transport.requests) == 2
    await provider.aclose()


async def test_bounded_concurrency_and_lru(tmp_path):
    transport = Transport(delay=0.02)
    provider = VolcengineSeed3Provider(
        tmp_path, KEY, transport=transport, max_concurrency=2, cache_size=2
    )
    requests = [replace(REQUEST, text=str(index)) for index in range(8)]
    await asyncio.gather(*(provider.synthesize_expressive(item) for item in requests))
    assert transport.maximum == 2
    assert len(provider._cache) == 2
    await provider.synthesize_expressive(requests[0])
    assert len(transport.requests) == 8
    await provider.aclose()


@pytest.mark.parametrize("status,threshold", [(401, 1), (403, 1), (429, 3), (503, 3)])
async def test_circuit_opens_without_retrying(tmp_path, status, threshold):
    transport = Transport(status=status)
    provider = VolcengineSeed3Provider(tmp_path, KEY, transport=transport)
    for _index in range(threshold + 2):
        with pytest.raises(TTSError):
            await provider.synthesize_expressive(REQUEST)
    assert len(transport.requests) == threshold
    assert not list(tmp_path.glob("*.env.json"))
    await provider.aclose()


async def test_timeout_is_bounded_and_late_result_is_not_cached(tmp_path):
    transport = Transport(delay=0.06)
    provider = VolcengineSeed3Provider(
        tmp_path, KEY, transport=transport, timeout_s=0.01
    )
    with pytest.raises(TTSError):
        await asyncio.wait_for(provider.synthesize_expressive(REQUEST), 0.04)
    await provider.aclose()
    assert not list(tmp_path.glob("*.wav"))


async def test_profile_defaults_and_legacy_fallback(tmp_path):
    transport = Transport()
    profile = VoiceProfile("voice", "zh-CN-x-sichuan", ("爽朗",), 1.08)
    provider = VolcengineSeed3Provider(
        tmp_path, KEY, transport=transport, profile_map={"voice": profile}
    )
    audio = await provider.synthesize("勾", "voice")
    body = json.loads(transport.requests[0].data)
    assert body["language_code"] == profile.language_code
    assert body["voice_settings"]["instructions"] == ["爽朗"]

    class Legacy:
        async def synthesize(self, text, voice_id):
            assert (text, voice_id) == (REQUEST.text, REQUEST.voice_id)
            return audio

    assert await synthesize_speech(Legacy(), REQUEST) == audio
    assert speech_fingerprint(REQUEST, model="a") != speech_fingerprint(
        REQUEST, model="b"
    )
    await provider.aclose()


def test_audio_limit_and_total_read_deadline():
    chunk = audio_line(b"\0\1" * 200000)
    response = Response([READY, *([chunk] * 12), FINAL])
    assert MAX_AUDIO_BYTES < 400000 * 12
    with pytest.raises(TTSError):
        Seed3HTTP(transport=lambda _r, _t: response).synthesize(REQUEST, KEY)
    assert response.closed
    response = Response([READY, audio_line(), FINAL], delay=0.02)
    with pytest.raises(TTSError):
        Seed3HTTP(timeout_s=0.01, transport=lambda _r, _t: response).synthesize(
            REQUEST, KEY
        )
    assert response.closed


@pytest.mark.parametrize(
    "error", [TimeoutError(KEY), ConnectionError(KEY), RuntimeError(KEY)]
)
def test_arbitrary_transport_exceptions_are_redacted(error, caplog):
    def transport(_request, _timeout):
        raise error

    with pytest.raises(TTSError) as caught:
        Seed3HTTP(transport=transport).synthesize(REQUEST, KEY)
    assert KEY not in str(caught.value) + repr(caught.value) + caplog.text


def test_urllib_http_error_is_classified_and_redacted():
    def transport(_request, _timeout):
        raise HTTPError("https://synthetic.invalid", 401, KEY, None, None)

    with pytest.raises(TTSError) as caught:
        Seed3HTTP(transport=transport).synthesize(REQUEST, KEY)
    assert caught.value.status == 401
    assert KEY not in str(caught.value)


async def test_optional_fallback_and_corrupt_disk_recovery(tmp_path):
    transport = Transport()
    provider = VolcengineSeed3Provider(tmp_path, KEY, transport=transport)
    audio = await provider.synthesize_expressive(REQUEST)
    await provider.aclose()
    audio.wav_path.write_bytes(b"corrupted")
    recovered = VolcengineSeed3Provider(tmp_path, KEY, transport=transport)
    assert (await recovered.synthesize_expressive(REQUEST)).duration_ms > 0
    assert len(transport.requests) == 2
    fallback = VolcengineSeed3Provider(
        tmp_path, KEY, transport=Transport(status=401), fallback_provider=recovered
    )
    assert await fallback.synthesize_expressive(REQUEST) == audio
    await fallback.aclose()
    await recovered.aclose()


@pytest.mark.parametrize("flag", [None, False, 0, 1, "true"])
def test_final_must_explicitly_be_true(flag):
    final = line("final", is_final=flag, reason="TTS_STREAM_FINAL_REASON_CLOSED")
    transport = Transport(raw=READY + audio_line() + final)
    with pytest.raises(TTSError):
        Seed3HTTP(transport=transport).synthesize(REQUEST, KEY)


def test_final_requires_flag_even_with_closed_reason():
    raw = READY + audio_line() + line("final", reason="TTS_STREAM_FINAL_REASON_CLOSED")
    with pytest.raises(TTSError):
        Seed3HTTP(transport=Transport(raw)).synthesize(REQUEST, KEY)
