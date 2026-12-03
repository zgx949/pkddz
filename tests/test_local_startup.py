"""Focused launcher tests use isolated history and fake build tools, never upstreams."""

import fcntl
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import tempfile
from pathlib import Path

import pytest

from pkddz.server.roles.seat_roles import default_roles, resolve_snapshot
from pkddz.server.roles.seat_roles_store import DIRECTORY, read_snapshot, write_snapshot
from pkddz.store import open_database

REPO = Path(__file__).resolve().parent.parent
FAKE_NPM = """#!/usr/bin/env python3
import pathlib, sys
out = pathlib.Path(sys.argv[sys.argv.index("--outDir") + 1])
(out / "assets").mkdir(parents=True, exist_ok=True)
(out / "index.html").write_text("<!doctype html><title>fixture</title>")
(out / "assets/app.js").write_text("// offline test build")
"""


@pytest.fixture
def installation():
    parent = REPO / ".local"
    parent.mkdir(mode=0o700, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="launcher tests ", dir=parent))
    root.chmod(0o700)
    shutil.copytree(REPO / "scripts", root / "scripts")
    shutil.copytree(REPO / "config", root / "config")
    (root / ".venv").symlink_to(REPO / ".venv", target_is_directory=True)
    (root / "web/node_modules").mkdir(parents=True)
    (root / "web/node_modules/.package-lock.json").write_text('{"packages":{}}')
    (root / "web/package-lock.json").write_text('{"packages":{}}')
    (root / "web/index.html").write_text("fixture build input")
    (root / "bin").mkdir()
    (root / "bin/npm").write_text(FAKE_NPM)
    (root / "bin/npm").chmod(0o700)
    try:
        yield root
    finally:
        shutil.rmtree(root)


def command(root, script, *args):
    environment = os.environ.copy()
    environment.pop("PKDDZ_LOCAL_DIR", None)
    environment["PATH"] = str(root / "bin") + os.pathsep + environment["PATH"]
    return subprocess.run(  # noqa: S603 - only isolated repository launcher argv.
        [str(root / "scripts" / script), *map(str, args)],
        cwd="/",
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )


def prepare(root):
    result = command(root, "prepare-local.sh", "--new")
    assert result.returncode == 0, result.stderr
    return root / ".local/pkddz"


def contents(paths):
    return {path: path.read_bytes() for path in paths}


def test_any_cwd_spaces_new_permissions_and_offline_guidance(installation):
    home = prepare(installation)
    manifest = json.loads((home / "serve.json").read_text())
    assert manifest["database"] == "data/facts.sqlite"
    assert manifest["web_dist"] == "web-dist"
    assert manifest["arena"]["budget_limit_enabled"] is False
    assert [track["id"] for track in manifest["tracks"]] == [
        "arena",
        "arena-showmatch-v1",
    ]
    assert home.stat().st_mode & 0o777 == 0o700
    assert (home / "credentials").stat().st_mode & 0o777 == 0o700
    assert (home / "credentials/referee.token").stat().st_mode & 0o777 == 0o600
    result = command(installation, "start-local.sh", "--check")
    assert result.returncode == 0, result.stderr
    assert "disabled; set DEEPSEEK_API_KEY" in result.stdout
    assert "no HTTP or upstream requests" in result.stdout


def test_repeat_prepare_and_check_preserve_database_token_and_history(installation):
    home = prepare(installation)
    ledger = home / "data/arena-ledger.json"
    ledger.write_text('{"version":1,"games":{}}')
    journal = home / "data/showmatch-journals/history.json"
    journal.write_text('{"fixture":"historical fact"}')
    selected = [
        home / "data/facts.sqlite",
        home / "credentials/referee.token",
        ledger,
        journal,
    ]
    before = contents(selected)
    assert command(installation, "prepare-local.sh").returncode == 0
    assert command(installation, "start-local.sh", "--check").returncode == 0
    assert contents(selected) == before
    rejected = command(installation, "prepare-local.sh", "--new")
    assert rejected.returncode == 1
    assert "never overwrites history" in rejected.stderr
    assert contents(selected) == before


def test_fingerprint_detects_source_change_and_rebuilds_only_when_needed(installation):
    home = prepare(installation)
    stamp = home / "frontend.sha256"
    initial = stamp.stat().st_mtime_ns
    assert command(installation, "prepare-local.sh").returncode == 0
    assert stamp.stat().st_mtime_ns == initial
    (installation / "web/index.html").write_text("new frontend input")
    result = command(installation, "start-local.sh", "--check")
    assert result.returncode == 1
    assert "Frontend inputs changed" in result.stderr
    assert command(installation, "build-local.sh").returncode == 0
    assert stamp.stat().st_mtime_ns != initial
    (home / "web-dist/assets/app.js").unlink()
    assert command(installation, "start-local.sh", "--check").returncode == 1
    assert command(installation, "build-local.sh").returncode == 0
    assert (home / "web-dist/assets/app.js").is_file()


@pytest.mark.parametrize("missing", ["python", "node_modules", "configuration"])
def test_first_install_missing_dependency_and_configuration_guidance(
    installation, missing
):
    expected = "Not prepared"
    if missing == "python":
        (installation / ".venv").unlink()
        expected = "uv sync --extra server --extra llm"
    if missing == "node_modules":
        shutil.rmtree(installation / "web/node_modules")
        expected = "npm ci"
    args = ["--check"]
    if missing == "node_modules":
        args = ["--new"]
    result = command(installation, "prepare-local.sh", *args)
    assert result.returncode == 1
    assert expected in result.stderr
    assert not (installation / ".local/pkddz").exists()


def test_port_occupied_refuses_without_mutating_history(installation):
    home = prepare(installation)
    before = (home / "data/facts.sqlite").read_bytes()
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        result = command(installation, "start-local.sh", "--port", port)
        assert result.returncode == 1
        assert "Listen port unavailable" in result.stderr
        assert listener.getsockname()[1] == port
    assert (home / "data/facts.sqlite").read_bytes() == before
    assert not (home / "data/arena-ledger.json").exists()


def test_launch_lock_refuses_second_owner(installation):
    home = prepare(installation)
    path = home.parent / "pkddz.launcher.lock"
    with path.open("rb") as owner:
        fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = command(installation, "prepare-local.sh")
    assert result.returncode == 1
    assert "already in use" in result.stderr


def preview(root):
    source = root / "preview source"
    source.mkdir(mode=0o700)
    for name in ("audio", "overrides", "journals", "credentials"):
        (source / name).mkdir(mode=0o700)
    (source / "audio/retained.wav").write_bytes(b"fixture historical cache")
    (source / "journals/history.json").write_text('{"original":"journal"}')
    (source / "ledger.json").write_text('{"version":1,"games":{}}')
    (source / "credentials/providers.env").write_text("# no paid providers\n")
    (source / "credentials/providers.env").chmod(0o600)
    token = source / "credentials/referee.token"
    token.write_text("synthetic-preview-token-preserved-1234")
    token.chmod(0o600)
    document = json.loads((root / "config/local.example.json").read_text())
    document.update(
        database="facts.sqlite", audio_dir="audio", overrides_dir="overrides"
    )
    document["arena"]["ledger_path"] = "ledger.json"
    document["showmatch"]["journal_dir"] = "journals"
    (source / "serve.json").write_text(json.dumps(document))
    database = open_database(source / "facts.sqlite")
    database.execute("CREATE TABLE migration_fixture (fact TEXT)")
    database.execute("INSERT INTO migration_fixture VALUES ('retain WAL history')")
    database.commit()
    return source, database


def migrate_command(root, source):
    return command(
        root,
        "prepare-local.sh",
        "--from-preview",
        source / "serve.json",
        "--source-stopped",
        "--referee-token-file",
        source / "credentials/referee.token",
    )


def test_migration_uses_backup_preserves_wal_ledger_journal_audio_and_token(
    installation,
):
    source, connection = preview(installation)
    try:
        assert (source / "facts.sqlite-wal").stat().st_size > 0
        result = migrate_command(installation, source)
        assert result.returncode == 0, result.stderr
        home = installation / ".local/pkddz"
        with sqlite3.connect(home / "data/facts.sqlite") as snapshot:
            assert snapshot.execute(
                "SELECT fact FROM migration_fixture"
            ).fetchone() == ("retain WAL history",)
        assert (home / "data/arena-ledger.json").read_bytes() == (
            source / "ledger.json"
        ).read_bytes()
        assert (home / "data/audio/retained.wav").read_bytes() == (
            source / "audio/retained.wav"
        ).read_bytes()
        assert (home / "data/showmatch-journals/history.json").read_bytes() == (
            source / "journals/history.json"
        ).read_bytes()
        assert (home / "credentials/referee.token").read_bytes() == (
            source / "credentials/referee.token"
        ).read_bytes()
        before = (home / "data/facts.sqlite").read_bytes()
        assert migrate_command(installation, source).returncode == 1
        assert (home / "data/facts.sqlite").read_bytes() == before
    finally:
        connection.close()


@pytest.mark.parametrize("active", ["sqlite", "runner", "ledger"])
def test_migration_refuses_active_writers_and_cleans_staging(installation, active):
    source, connection = preview(installation)
    lock = None
    try:
        if active == "sqlite":
            connection.execute("BEGIN IMMEDIATE")
        else:
            lock_path = source / "facts.sqlite.runner.lock"
            if active == "ledger":
                lock_path = source / "ledger.json.lock"
            lock = lock_path.open("a+b")
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = migrate_command(installation, source)
        assert result.returncode == 1
        assert not (installation / ".local/pkddz").exists()
        assert not list((installation / ".local").glob(".pkddz-stage-*"))
    finally:
        if lock is not None:
            lock.close()
        connection.close()


def test_seed3_missing_credential_is_clear_and_never_echoes_input(installation):
    home = prepare(installation)
    path = home / "serve.json"
    document = json.loads(path.read_text())
    document["tts"] = {
        "mode": "volcengine_seed3",
        "env_file": "credentials/providers.env",
    }
    path.write_text(json.dumps(document))
    result = command(installation, "start-local.sh", "--check")
    assert result.returncode == 1
    assert "Seed3 missing: set VOLCENGINE_TTS_API_KEY" in result.stderr


def test_migration_requires_explicit_stopped_and_token_path(installation):
    result = command(
        installation, "prepare-local.sh", "--from-preview", "does-not-exist.json"
    )
    assert result.returncode == 2
    assert "--source-stopped and --referee-token-file PATH" in result.stderr


def test_all_five_providers_can_be_checked_without_requests_or_secret_output(
    installation,
):
    home = prepare(installation)
    provider = home / "credentials/providers.env"
    provider.write_text(
        "DEEPSEEK_API_KEY=synthetic-deepseek\nVOLCENGINE_TTS_API_KEY=synthetic-seed3\n"
    )
    gateway = home / "credentials/gateway.env"
    gateway.write_text(
        "SUB2API_BASE_URL=https://gateway.example\n"
        "SUB2API_CODEX_API_KEY=synthetic-codex\n"
        "SUB2API_CLAUDE_API_KEY=synthetic-claude\n"
        "SUB2API_GEMINI_API_KEY=synthetic-gemini\n"
    )
    path = home / "serve.json"
    document = json.loads(path.read_text())
    document["arena"]["gateway"] = {"env_file": "credentials/gateway.env"}
    document["tts"] = {
        "mode": "volcengine_seed3",
        "env_file": "credentials/providers.env",
    }
    path.write_text(json.dumps(document))
    result = command(installation, "start-local.sh", "--check")
    assert result.returncode == 0, result.stderr
    assert "openai, claude, gemini" in result.stdout
    assert "Seed3: configured (not probed)" in result.stdout
    assert "synthetic-" not in result.stdout + result.stderr


def test_stale_dependency_lock_gives_install_guidance_without_reinstall(installation):
    home = prepare(installation)
    before = (home / "data/facts.sqlite").read_bytes()
    installed = installation / "web/node_modules/.package-lock.json"
    installed.write_text('{"packages":{"node_modules/fake":{"version":"old"}}}')
    result = command(installation, "start-local.sh", "--check")
    assert result.returncode == 1
    assert "npm ci" in result.stderr
    assert (home / "data/facts.sqlite").read_bytes() == before


@pytest.mark.parametrize(
    "damage", ["none", "hash", "game-id", "link", "directory-link", "parent-link"]
)
def test_migration_preserves_or_rejects_private_role_snapshots(installation, damage):
    """Stopped migration validates roles under the same original source locks."""
    source, connection = preview(installation)
    database = source / "facts.sqlite"
    snapshot = resolve_snapshot("arena-history", default_roles(), ("A", "B", "C"))
    write_snapshot(database, snapshot)
    path = source / DIRECTORY / "arena-history.json"
    original = path.read_bytes()
    damage_role_snapshot(source, path, original, damage)
    try:
        result = migrate_command(installation, source)
        home = installation / ".local/pkddz"
        if damage == "none":
            assert result.returncode == 0, result.stderr
            assert (
                read_snapshot(home / "data/facts.sqlite", "arena-history") == snapshot
            )
            assert (
                home / "data" / DIRECTORY / "arena-history.json"
            ).read_bytes() == original
        else:
            assert result.returncode == 1, result.stderr
            assert not home.exists()
    finally:
        connection.close()


def damage_role_snapshot(source, path, original, damage):
    """Damage one isolated migration source while preserving the original fixture."""
    if damage == "hash":
        raw = json.loads(original)
        raw["roles"][0]["display_name"] = "tampered"
        path.write_text(json.dumps(raw))
    elif damage == "game-id":
        path.rename(path.with_name("arena-wrong.json"))
    elif damage == "link":
        path.rename(source / "external.json")
        path.symlink_to(source / "external.json")
    elif damage == "directory-link":
        path.parent.rename(source / "external-roles")
        (source / DIRECTORY).symlink_to(
            source / "external-roles", target_is_directory=True
        )
    elif damage == "parent-link":
        alias = source / "alias"
        alias.symlink_to(source, target_is_directory=True)
        document = json.loads((source / "serve.json").read_text())
        document["database"] = "alias/facts.sqlite"
        (source / "serve.json").write_text(json.dumps(document))
