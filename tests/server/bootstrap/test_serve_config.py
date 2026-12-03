"""严格显式清单与真实资源失败必须发生在监听之前。"""

import json
import os
import sqlite3
import wave

import pytest
import yaml
from pydantic import ValidationError
from tests.server.bootstrap.serve_support import fixture_manifest, seats, write_manifest

from pkddz.server.bootstrap.serve_config import load_manifest
from pkddz.tts import MacOSSayProvider, WavImportProvider


def test_manifest_is_frozen_relative_and_explicit(tmp_path, monkeypatch):
    path, document = fixture_manifest(tmp_path)
    monkeypatch.chdir(tmp_path.parent)
    manifest = load_manifest(path)
    assert manifest.database == tmp_path / "facts.sqlite"
    assert manifest.tts.recordings[0].wav_path == tmp_path / "recording.wav"
    assert manifest.start_dealt_games == ()
    assert manifest.host == "127.0.0.1"
    assert isinstance(manifest.provider(), WavImportProvider)
    with pytest.raises(ValidationError):
        manifest.port = 9999
    document["tts"] = {"mode": "macos_say"}
    assert isinstance(
        load_manifest(write_manifest(path, document)).provider(), MacOSSayProvider
    )


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("host", ".".join(["0"] * 4)),
        ("host", "::"),
        ("host", "8.8.8.8"),
        ("port", True),
        ("port", "8100"),
        ("port", 0),
        ("port", 65536),
        ("port", 1.1),
        ("shutdown_drain_timeout_s", float("nan")),
        ("stop_timeout_s", float("inf")),
        ("stop_timeout_s", 0),
        ("stop_timeout_s", True),
        ("api_key", "synthetic-secret"),
        ("tracks", []),
        ("audio_hashes", ["A" * 64]),
        ("audio_hashes", ["a" * 63]),
        ("tts", {"mode": "cloud"}),
        ("tts", {"mode": "macos_say", "api_key": "synthetic-secret"}),
        ("seats", {}),
    ],
)
def test_invalid_or_unknown_values_rejected(tmp_path, key, value):
    path, document = fixture_manifest(tmp_path)
    document[key] = value
    with pytest.raises(ValueError):
        load_manifest(write_manifest(path, document))


@pytest.mark.parametrize("suffix", ["json", "yaml"])
@pytest.mark.parametrize("nested", [False, True])
def test_duplicate_keys_rejected_at_every_depth(tmp_path, suffix, *, nested):
    path, document = fixture_manifest(tmp_path)
    path = path.with_suffix(f".{suffix}")
    raw = json.dumps(document)
    duplicate = '"port": 8100, "port": 8101'
    raw = raw.replace('"port": 8100', duplicate)
    if nested:
        raw = json.dumps(document).replace(
            '"mode": "wav_import"', '"mode": "wav_import", "mode": "macos_say"'
        )
    path.write_text(raw)
    with pytest.raises(ValueError, match="Duplicate"):
        load_manifest(path)


@pytest.mark.parametrize("number", [".nan", ".inf", "-.inf", "1.0e+999"])
def test_yaml_nonfinite_rejected(tmp_path, number):
    path, document = fixture_manifest(tmp_path)
    path = path.with_suffix(".yaml")
    path.write_text(yaml.safe_dump(document) + f"stop_timeout_s: {number}\n")
    with pytest.raises(ValueError):
        load_manifest(path)


@pytest.mark.parametrize("kind", ["track", "seats", "games", "recordings"])
def test_duplicate_resource_declarations_rejected(tmp_path, kind):
    path, document = fixture_manifest(tmp_path)
    if kind == "track":
        document["tracks"] *= 2
    elif kind == "seats":
        document["seats"]["default"][1] = seats()[0]
    elif kind == "games":
        document["seats"]["games"] = [{"game_id": "game", "seats": seats()}] * 2
    else:
        document["tts"]["recordings"] *= 2
    with pytest.raises(ValueError):
        load_manifest(write_manifest(path, document))


@pytest.mark.parametrize("name", ["database", "web_dist", "audio_dir", "overrides_dir"])
def test_missing_resources_are_never_created(tmp_path, name):
    path, document = fixture_manifest(tmp_path)
    document[name] = "absent"
    with pytest.raises((ValueError, OSError)):
        load_manifest(write_manifest(path, document))
    assert not (tmp_path / "absent").exists()


@pytest.mark.parametrize(
    "name", ["facts.sqlite", "dist", "audio", "overrides", "recording.wav"]
)
def test_declared_symlink_resources_rejected(tmp_path, name):
    path, _ = fixture_manifest(tmp_path)
    original = tmp_path / name
    moved = tmp_path / (name.replace("/", "-") + "-real")
    original.rename(moved)
    original.symlink_to(moved)
    with pytest.raises((ValueError, OSError)):
        load_manifest(path)


@pytest.mark.parametrize("version", [0, 1, 9999])
def test_wrong_schema_never_migrates_or_writes(tmp_path, version):
    path, _ = fixture_manifest(tmp_path)
    database = tmp_path / "facts.sqlite"
    with sqlite3.connect(database) as connection:
        connection.execute(f"PRAGMA user_version={version}")
    before = database.read_bytes()
    with pytest.raises(ValueError, match="Current"):
        load_manifest(path)
    assert database.read_bytes() == before


@pytest.mark.parametrize("name", ["facts.sqlite", "recording.wav", "dist/index.html"])
def test_declared_hardlinks_rejected(tmp_path, name):
    path, _ = fixture_manifest(tmp_path)
    os.link(tmp_path / name, tmp_path / "hardlink")
    with pytest.raises((ValueError, OSError)):
        load_manifest(path)


def test_all_games_need_explicit_complete_presentations(tmp_path):
    path, document = fixture_manifest(tmp_path)
    document["seats"] = {"games": [{"game_id": "other", "seats": seats()}]}
    with pytest.raises(ValueError, match="Missing"):
        load_manifest(write_manifest(path, document))


@pytest.mark.parametrize("content", [b"bad WAV", b"", b"RIFF\x00\x00\x00\x00WAVE"])
def test_invalid_recordings_rejected(tmp_path, content):
    path, _ = fixture_manifest(tmp_path)
    (tmp_path / "recording.wav").write_bytes(content)
    with pytest.raises((ValueError, EOFError, wave.Error)):
        load_manifest(path)
