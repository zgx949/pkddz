"""Production build and real loopback HTTP acceptance on an owned offline port."""

import http.client
import json
import os
import selectors
import shutil
import signal
import socket
import subprocess
import tempfile
import wave
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
AUDIO_HASH = "a" * 64


def launch(script, home, *args):
    environment = os.environ.copy()
    environment["PKDDZ_LOCAL_DIR"] = str(home)
    environment["HTTP_PROXY"] = "http://127.0.0.1:9"
    environment["HTTPS_PROXY"] = "http://127.0.0.1:9"
    environment["NO_PROXY"] = "127.0.0.1,localhost,::1"
    return subprocess.Popen(  # noqa: S603 - owned launcher paths, no credential values.
        [str(REPO / "scripts" / script), *map(str, args)],
        cwd="/",
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )


def ready(process):
    output = b""
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ)
        while b"Uvicorn running on" not in output:
            assert selector.select(timeout=20), (
                "Owned fixture server did not become ready"
            )
            chunk = os.read(process.stdout.fileno(), 65536)
            assert chunk, output.decode(errors="replace")
            output += chunk


def request(port, path, body=None, token=None):
    headers = {}
    method = "GET"
    encoded = None
    if token is not None:
        headers["Authorization"] = "Bearer " + token
    if body is not None:
        method = "POST"
        encoded = json.dumps(body)
        headers.update({"Content-Type": "application/json", "X-Arena-Request": "1"})
        headers["Origin"] = f"http://127.0.0.1:{port}"
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    try:
        connection.request(method, path, encoded, headers)
        response = connection.getresponse()
        return response.status, response.getheader("Content-Type"), response.read()
    finally:
        connection.close()


def document(port, path, body=None, token=None):
    status, content_type, content = request(port, path, body, token)
    assert status in (200, 201), (path, status, content)
    assert "application/json" in content_type
    return json.loads(content)


def offline_media(home):
    path = home / "serve.json"
    manifest = json.loads(path.read_text())
    manifest["audio_hashes"] = [AUDIO_HASH]
    manifest["arena"]["deal_animation_ms"] = 0
    path.write_text(json.dumps(manifest))
    wav = home / "data/audio" / (AUDIO_HASH + ".wav")
    with wave.open(str(wav), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(8000)
        stream.writeframes(b"\x00\x10\x00\xf0" * 320)
    return wav


@pytest.fixture
def service():
    parent = REPO / ".local"
    parent.mkdir(mode=0o700, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="http fixture ", dir=parent))
    home = root / "persistent home"
    process = None
    try:
        prepare = launch("prepare-local.sh", home, "--new")
        output, _ = prepare.communicate(timeout=60)
        assert prepare.returncode == 0, output.decode(errors="replace")
        offline_media(home)
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]
        assert port != 8427
        process = launch("start-local.sh", home, "--port", port)
        ready(process)
        yield home, port
    finally:
        if process is not None:
            process.send_signal(signal.SIGINT)
            try:
                shutdown, _ = process.communicate(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                shutdown, _ = process.communicate()
        shutil.rmtree(root)
        if process is not None:
            assert process.returncode in (0, -signal.SIGINT)
            assert b"Application shutdown complete" in shutdown


def check_pages_and_media(home, port):
    for route in ("/", "/stage", "/director"):
        status, content_type, content = request(port, route)
        assert status == 200
        assert "text/html" in content_type
        assert b'<div id="root">' in content
    assets = home / "web-dist/assets"
    for pattern, mime in (("*.mp3", "audio/mpeg"), ("*.png", "image/png")):
        asset = next(assets.glob(pattern))
        status, content_type, content = request(port, "/assets/" + asset.name)
        assert status == 200
        assert content_type == mime
        assert content == asset.read_bytes()
    status, content_type, content = request(port, f"/media/audio/{AUDIO_HASH}.wav")
    assert status == 200
    assert content_type == "audio/wav"
    assert content[:4] == b"RIFF"
    assert content == (home / f"data/audio/{AUDIO_HASH}.wav").read_bytes()


def check_tracks_and_bots(home, port):
    token = (home / "credentials/referee.token").read_text().strip()
    tracks = document(port, "/referee/tracks", token=token)
    assert {track["id"] for track in tracks} == {
        "arena",
        "arena-showmatch-v1",
    }
    assert document(port, "/referee/games", token=token) == []
    for mode in ("arena", "showmatch"):
        status = document(port, f"/api/{mode}/status")
        if mode == "arena":
            assert set(status["configured_players"]) == {"greedy_bot", "random_bot"}
        else:
            assert status["active"] is None
        created = document(port, f"/api/{mode}/games", {"players": ["greedy_bot"] * 3})
        game_id = created.get("game_id", created.get("active_game_id"))
        code, _, _ = request(port, f"/api/{mode}/games/{game_id}/stop", {})
        assert code in (200, 409)
        if mode == "showmatch":
            archive = document(
                port, f"/api/showmatch/games/{game_id}/archive", token=token
            )
            assert archive["journal"]
    games = document(port, "/referee/games", token=token)
    assert {game["track_id"] for game in games} == {"arena", "arena-showmatch-v1"}
    assert (home / "data/arena-ledger.json").is_file()
    assert list((home / "data/showmatch-journals").iterdir())


def test_production_pages_assets_wav_and_both_director_tracks(service):
    home, port = service
    check_pages_and_media(home, port)
    second = launch("start-local.sh", home, "--port", port)
    output, _ = second.communicate(timeout=10)
    assert second.returncode == 1
    assert b"already in use" in output
    check_tracks_and_bots(home, port)
