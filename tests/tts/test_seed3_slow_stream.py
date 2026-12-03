"""Real loopback drip streams exercise socket deadlines, never a cloud endpoint."""

import asyncio
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import BaseRequestHandler, ThreadingTCPServer
from types import SimpleNamespace

import pytest
from tests.tts.seed3_support import FINAL, PCM, READY, audio_line

from pkddz.tts import SpeechRequest, TTSError, VolcengineSeed3Provider
from pkddz.tts.providers.seed3_http import Seed3HTTP
from pkddz.tts.providers.seed3_transport import RequestControl, _Response


class SlowServer(ThreadingHTTPServer):
    """One local server with observable request and peer-close boundaries."""

    daemon_threads = True

    def __init__(self, mode):
        """Use an ephemeral loopback port and a bounded fixture shutdown."""
        super().__init__(("127.0.0.1", 0), SlowHandler)
        self.mode = mode
        self.stop = threading.Event()
        self.entered = threading.Event()
        self.peer_closed = threading.Event()


class SlowHandler(BaseHTTPRequestHandler):
    """Keep sending bytes more often than the socket inactivity timeout."""

    protocol_version = "HTTP/1.1"

    def log_message(self, *_args):
        """Keep fixture output free of HTTP headers and credentials."""

    def do_POST(self):
        """Drip either headers or body, or keep the body completely silent."""
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.server.mode != "headers":
            self.send_response(200)
            self.send_header("Content-Length", "1000000")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.flush()
        self.server.entered.set()
        try:
            self._drip()
        except (BrokenPipeError, ConnectionResetError):
            self.server.peer_closed.set()
        finally:
            self.close_connection = True

    def _drip(self):
        if self.server.mode == "idle":
            self.connection.settimeout(0.5)
            if not self.connection.recv(1):
                self.server.peer_closed.set()
            return
        byte = b" "
        if self.server.mode == "headers":
            byte = b"H"
        while not self.server.stop.wait(0.02):
            self.wfile.write(byte)
            self.wfile.flush()


@pytest.fixture(params=["body", "headers", "idle"])
def slow_server(request):
    server = SlowServer(request.param)
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
    )
    thread.start()
    try:
        yield server
    finally:
        server.stop.set()
        server.shutdown()
        server.server_close()
        thread.join(0.5)
        assert not thread.is_alive()


def provider_at(tmp_path, server, *, timeout_s=0.1, max_concurrency=3):
    return VolcengineSeed3Provider(
        tmp_path,
        "synthetic-loopback-only",
        timeout_s=timeout_s,
        base_url=f"http://127.0.0.1:{server.server_port}",
        max_concurrency=max_concurrency,
    )


async def test_slow_drip_total_deadline_closes_worker(tmp_path, slow_server):
    provider = provider_at(tmp_path, slow_server)
    started = time.monotonic()
    with pytest.raises(TTSError):
        await asyncio.wait_for(provider.synthesize("三", "test"), 0.5)
    assert time.monotonic() - started < 0.5
    await asyncio.wait_for(provider.aclose(), 0.35)
    assert not provider._workers and not provider._controls
    assert not list(tmp_path.glob("*.wav"))
    assert await asyncio.to_thread(slow_server.peer_closed.wait, 0.3)


async def test_close_interrupts_connection_before_long_deadline(tmp_path, slow_server):
    provider = provider_at(tmp_path, slow_server, timeout_s=5)
    pending = asyncio.create_task(provider.synthesize("三", "test"))
    assert await asyncio.to_thread(slow_server.entered.wait, 0.5)
    started = time.monotonic()
    await asyncio.wait_for(provider.aclose(), 0.35)
    assert time.monotonic() - started < 0.35
    with pytest.raises(TTSError):
        await pending
    assert not provider._workers and not provider._controls
    assert await asyncio.to_thread(slow_server.peer_closed.wait, 0.3)


async def test_deadlines_release_saturated_slots_and_queued_requests(
    tmp_path, slow_server
):
    provider = provider_at(tmp_path, slow_server, max_concurrency=2)
    calls = [provider.synthesize(str(index), "test") for index in range(5)]
    results = await asyncio.wait_for(
        asyncio.gather(*calls, return_exceptions=True), 0.7
    )
    assert all(isinstance(result, TTSError) for result in results)
    await asyncio.wait_for(provider.aclose(), 0.35)
    assert not provider._workers and not provider._controls
    assert provider._semaphore._value == 2


async def test_synchronous_http_has_its_own_absolute_deadline(slow_server):
    client = Seed3HTTP(
        base_url=f"http://127.0.0.1:{slow_server.server_port}", timeout_s=0.1
    )
    call = asyncio.to_thread(
        client.synthesize, SpeechRequest("三", "test"), "synthetic-loopback-only"
    )
    with pytest.raises(TTSError):
        await asyncio.wait_for(call, 0.5)


class SilentTLSHandler(BaseRequestHandler):
    """Read ClientHello but never send a TLS handshake response."""

    def handle(self):
        """Expose a blocked TLS handshake and observe the peer's native close."""
        self.request.settimeout(0.5)
        self.request.recv(4096)
        self.server.entered.set()
        while self.request.recv(4096):
            continue
        self.server.peer_closed.set()


async def test_close_interrupts_tls_handshake(tmp_path):
    server = ThreadingTCPServer(("127.0.0.1", 0), SilentTLSHandler)
    server.daemon_threads = True
    server.entered, server.peer_closed = threading.Event(), threading.Event()
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
    )
    thread.start()
    provider = VolcengineSeed3Provider(
        tmp_path,
        "synthetic-tls-only",
        timeout_s=5,
        base_url=f"https://127.0.0.1:{server.server_address[1]}",
    )
    pending = asyncio.create_task(provider.synthesize("三", "test"))
    try:
        assert await asyncio.to_thread(server.entered.wait, 0.5)
        await asyncio.wait_for(provider.aclose(), 0.35)
        with pytest.raises(TTSError):
            await pending
        assert not provider._workers and not provider._controls
        assert await asyncio.to_thread(server.peer_closed.wait, 0.3)
    finally:
        await provider.aclose()
        server.shutdown()
        server.server_close()
        thread.join(0.5)


class ReplyHandler(BaseHTTPRequestHandler):
    """Successful JSONL and redirect responses for the production transport."""

    protocol_version = "HTTP/1.1"

    def log_message(self, *_args):
        """Never log synthetic request credentials."""

    def do_POST(self):
        """Record requests and send a complete finite fake synthesis response."""
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.server.paths.append(self.path)
        self.send_response(self.server.reply_status)
        body = READY + audio_line(self.server.pcm) + FINAL
        if self.server.no_final_newline:
            body = body.rstrip(b"\n")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.send_header("Location", "/must-not-follow")
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def reply_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), ReplyHandler)
    server.daemon_threads = True
    server.reply_status, server.paths = 200, []
    server.pcm, server.no_final_newline = PCM, False
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
    )
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(0.5)


async def test_real_http_success_still_publishes_verified_audio(tmp_path, reply_server):
    provider = provider_at(tmp_path, reply_server, timeout_s=1)
    try:
        audio = await provider.synthesize("三", "voice /中文")
        assert audio.duration_ms > 0 and audio.envelope_path.exists()
        assert reply_server.paths == [
            "/api/v3/text-to-speech/voice%20%2F%E4%B8%AD%E6%96%87/streaming"
        ]
    finally:
        await provider.aclose()


@pytest.mark.parametrize("no_final_newline", [False, True])
async def test_exact_length_closed_response_preserves_pcm_and_wav(
    tmp_path, reply_server, no_final_newline
):
    peak = round(32767 * 0.85)
    samples = peak.to_bytes(2, "little", signed=True)
    samples += (-peak).to_bytes(2, "little", signed=True)
    pcm = samples * 240
    reply_server.pcm, reply_server.no_final_newline = pcm, no_final_newline
    client = Seed3HTTP(
        base_url=f"http://127.0.0.1:{reply_server.server_port}", timeout_s=1
    )
    decoded = await asyncio.to_thread(
        client.synthesize, SpeechRequest("三", "test"), "synthetic-eof-only"
    )
    assert decoded == pcm
    provider = provider_at(tmp_path, reply_server, timeout_s=1)
    try:
        audio = await provider.synthesize("三", "test")
        with wave.open(str(audio.wav_path), "rb") as stream:
            assert (stream.getnchannels(), stream.getsampwidth()) == (1, 2)
            assert stream.getframerate() == 24000
            assert stream.getnframes() == len(pcm) // 2
            assert stream.readframes(stream.getnframes()) == pcm
    finally:
        await provider.aclose()


@pytest.mark.parametrize("cancelled", [False, True])
def test_closed_response_still_rejects_cancellation_or_expiry(cancelled):
    control = RequestControl(time.monotonic() - 1)
    if cancelled:
        control = RequestControl(time.monotonic() + 10)
        control.cancel()
    reply = _Response(
        SimpleNamespace(status=200, isclosed=lambda: True), None, control, None
    )
    with pytest.raises(TTSError):
        reply.read()


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
async def test_production_transport_never_follows_redirects(
    tmp_path, reply_server, status
):
    reply_server.reply_status = status
    provider = provider_at(tmp_path, reply_server, timeout_s=1)
    try:
        with pytest.raises(TTSError):
            await provider.synthesize("三", "voice")
        assert len(reply_server.paths) == 1
    finally:
        await provider.aclose()
