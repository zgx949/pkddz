import os

import pytest
from starlette.testclient import TestClient
from tests.server.http.show_media_support import show_harness, write_audio

from pkddz.server import create_app


@pytest.mark.parametrize("suffix", [".wav", ".env.json"])
@pytest.mark.parametrize("host", ["127.0.0.1", "::1", "localhost", "testclient"])
def test_unregistered_real_files_and_invalid_keys_never_serve(tmp_path, suffix, host):
    setup = show_harness(tmp_path)
    audio = write_audio(setup.config.local.audio, "a" * 64)
    with TestClient(create_app(setup.config), client=(host, 1)) as client:
        assert audio.wav_path.is_file()
        assert (
            client.get(f"/media/audio/{audio.wav_path.stem}{suffix}").status_code == 404
        )
        assert_invalid_paths(client, suffix)


def assert_invalid_paths(client, suffix):
    for key in ("a" * 63, "A" * 64, "g" * 64, "..%2Fsecret", "a" * 64 + "%00"):
        assert client.get(f"/media/audio/{key}{suffix}").status_code == 404


@pytest.mark.parametrize("suffix", [".wav", ".env.json"])
@pytest.mark.parametrize("host", ["192.0.2.1", "127.0.0.1.evil"])
def test_nonloopback_media_is_403_even_for_registered_media(tmp_path, suffix, host):
    setup = show_harness(tmp_path)
    audio = write_audio(setup.config.local.audio, "a" * 64)
    setup.registry.register(audio)
    with TestClient(create_app(setup.config), client=(host, 1)) as client:
        response = client.get(f"/media/audio/{audio.wav_path.stem}{suffix}")
        assert response.status_code == 403
        assert response.json() == {"detail": "Forbidden"}


@pytest.mark.parametrize("suffix", [".wav", ".env.json"])
@pytest.mark.parametrize(
    "kind", ["symlink", "hardlink", "directory", "fifo", "missing"]
)
def test_registered_replaced_inodes_are_404(tmp_path, suffix, kind):
    setup = show_harness(tmp_path)
    audio = write_audio(setup.config.local.audio, "a" * 64)
    setup.registry.register(audio)
    target = setup.config.local.audio / f"{audio.wav_path.stem}{suffix}"
    saved = tmp_path / "outside-secret"
    target.rename(saved)
    replace_media(target, saved, kind)
    with TestClient(create_app(setup.config), client=("127.0.0.1", 1)) as client:
        response = client.get(f"/media/audio/{audio.wav_path.stem}{suffix}")
        assert response.status_code == 404
        assert str(tmp_path) not in response.text


def replace_media(target, saved, kind):
    if kind == "symlink":
        target.symlink_to(saved)
    if kind == "hardlink":
        target.hardlink_to(saved)
    if kind == "directory":
        target.mkdir()
    if kind == "fifo":
        os.mkfifo(target)


@pytest.mark.parametrize(
    "content",
    [
        b"[]",
        b"[true]",
        b"[NaN]",
        b"[Infinity]",
        b"[1e999]",
        b"{}",
        b"private-secret",
        b"\xff",
    ],
)
def test_registered_corrupt_envelope_is_safe_503(tmp_path, content):
    setup = show_harness(tmp_path)
    audio = write_audio(setup.config.local.audio, "a" * 64)
    setup.registry.register(audio)
    audio.envelope_path.write_bytes(content)
    with TestClient(create_app(setup.config), client=("127.0.0.1", 1)) as client:
        response = client.get(f"/media/audio/{audio.wav_path.stem}.env.json")
        assert response.status_code == 503
        assert response.json() == {"detail": "Resource unavailable"}
        assert client.get(f"/media/audio/{audio.wav_path.stem}.wav").status_code == 200


def test_seed_missing_env_stays_404_and_symlink_audio_directory_rejected(tmp_path):
    setup = show_harness(tmp_path)
    audio = write_audio(setup.config.local.audio, "a" * 64)
    setup.registry.register(audio)
    audio.envelope_path.unlink()
    with TestClient(create_app(setup.config), client=("127.0.0.1", 1)) as client:
        assert (
            client.get(f"/media/audio/{audio.wav_path.stem}.env.json").status_code
            == 404
        )
    real = tmp_path / "moved-audio"
    setup.config.local.audio.rename(real)
    setup.config.local.audio.symlink_to(real, target_is_directory=True)
    with TestClient(create_app(setup.config), client=("127.0.0.1", 1)) as client:
        assert client.get(f"/media/audio/{audio.wav_path.stem}.wav").status_code == 404


def test_missing_peer_denied(tmp_path):
    setup = show_harness(tmp_path)
    with TestClient(create_app(setup.config), client=None) as client:
        assert client.get(f"/media/audio/{'a' * 64}.env.json").status_code == 403
