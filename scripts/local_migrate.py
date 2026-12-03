"""Explicit stopped-preview migration using SQLite backup and owned file locks."""

import fcntl
import shutil
import sqlite3
from contextlib import ExitStack, closing
from pathlib import Path

from local_files import (
    credential_file,
    private_directory,
    read_model,
    regular_file,
    temporary_path,
    write_document,
)

from pkddz.server.bootstrap.serve_config import ServeManifest
from pkddz.server.roles.seat_roles import RoleSnapshot
from pkddz.server.roles.seat_roles_store import (
    read_snapshot,
    role_directory,
    snapshot_names,
    write_snapshot,
)


def copy_file(source: Path, target: Path) -> None:
    """Copy one regular file exclusively; never hardlink a mutable resource."""
    regular_file(source)
    with source.open("rb") as reader, target.open("xb") as writer:
        shutil.copyfileobj(reader, writer)
    target.chmod(0o600)


def copy_tree(source: Path, target: Path) -> None:
    """Copy stopped journals/cache/overrides, refusing links and special files."""
    if source.is_symlink() or not source.is_dir():
        raise ValueError("Migration source directory is missing or a link")
    private_directory(target)
    for path in source.iterdir():
        copy_entry(path, target / path.name)


def copy_entry(source: Path, target: Path) -> None:
    """Recursively preserve filenames and contents without following links."""
    if source.is_symlink():
        raise ValueError("Migration refuses symbolic links")
    if source.is_dir():
        copy_tree(source, target)
    else:
        copy_file(source, target)


def file_lock(stack: ExitStack, path: Path) -> None:
    """Hold cooperating runner/ledger locks through the complete snapshot."""
    regular_file(path)
    stream = stack.enter_context(path.open("rb"))
    try:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise ValueError("Preview is still active; stop its owner first") from None


def source_locks(stack: ExitStack, model: ServeManifest) -> None:
    """Check existing runtime sidecars without creating or changing source files."""
    runner = Path(str(model.database) + ".runner.lock")
    if runner.exists():
        file_lock(stack, runner)
    if model.arena is not None:
        ledger = model.arena.ledger_path
        if not ledger.exists():
            raise ValueError("Preview ledger missing; refusing to reset history")
        for path in (ledger.with_name(ledger.name + ".lock"), ledger):
            if path.exists():
                file_lock(stack, path)


def backup_database(source: Path, target: Path) -> None:
    """SQLite online backup sees WAL; caller already holds BEGIN IMMEDIATE."""
    uri = source.absolute().as_uri() + "?mode=ro"
    with (
        closing(sqlite3.connect(uri, uri=True)) as reader,
        closing(sqlite3.connect(target)) as writer,
    ):
        reader.backup(writer)
        result = writer.execute("PRAGMA integrity_check").fetchone()
        if result != ("ok",):
            raise ValueError("SQLite snapshot integrity check failed")
    target.chmod(0o600)


def relocate_credential(source: Path | None, target: Path) -> str:
    """Keep explicit permanent private files; relocate temporary credentials."""
    if source is None:
        raise ValueError("Migration needs explicit credential files, not ambient env")
    credential_file(source)
    if temporary_path(source):
        copy_file(source, target)
        return "credentials/" + target.name
    return str(source)


def relocate_providers(document: dict, model: ServeManifest, home: Path) -> None:
    """Preserve all provider settings and fees; only change credential paths."""
    credentials = home / "credentials"
    if model.arena is not None:
        document["arena"]["env_file"] = relocate_credential(
            model.arena.env_file, credentials / "providers.env"
        )
        gateway = model.arena.gateway
        if gateway is not None:
            document["arena"]["gateway"]["env_file"] = relocate_credential(
                gateway.env_file, credentials / "gateway.env"
            )
    speech = document["tts"]
    if speech["mode"] == "volcengine_seed3":
        speech["env_file"] = relocate_credential(
            model.tts.env_file, credentials / "speech.env"
        )
    elif speech["mode"] == "wav_import":
        relocate_recordings(speech, home)


def relocate_recordings(speech: dict, home: Path) -> None:
    """Move explicitly mapped source WAV files into persistent local storage."""
    private_directory(home / "data/recordings")
    for index, recording in enumerate(speech["recordings"]):
        relative = f"data/recordings/{index}.wav"
        copy_file(Path(recording["wav_path"]), home / relative)
        recording["wav_path"] = relative


def snapshot_resources(model: ServeManifest, home: Path) -> dict:
    """Copy complete history sidecars while source writers remain excluded."""
    document = model.model_dump(mode="json")
    backup_database(model.database, home / "data/facts.sqlite")
    copy_role_snapshots(model.database, home / "data/facts.sqlite")
    document["database"] = "data/facts.sqlite"
    document["web_dist"] = "web-dist"
    for name in ("audio_dir", "overrides_dir"):
        relative = {"audio_dir": "data/audio", "overrides_dir": "data/overrides"}[name]
        copy_tree(getattr(model, name), home / relative)
        document[name] = relative
    if model.arena is not None:
        copy_file(model.arena.ledger_path, home / "data/arena-ledger.json")
        document["arena"]["ledger_path"] = "data/arena-ledger.json"
    if model.showmatch is not None:
        copy_tree(model.showmatch.journal_dir, home / "data/showmatch-journals")
        document["showmatch"]["journal_dir"] = "data/showmatch-journals"
    return document


def migrate(home: Path, source: Path, token: Path) -> None:
    """Migrate only an explicitly stopped source; do not listen or resume games."""
    model = read_model(source.absolute())
    regular_file(model.database)
    credential_file(token)
    uri = model.database.absolute().as_uri() + "?mode=rw"
    with ExitStack() as stack:
        source_locks(stack, model)
        guard = stack.enter_context(closing(sqlite3.connect(uri, uri=True, timeout=0)))
        # SQLite write exclusion spans DB backup AND ledger/journal/cache copying.
        # A second connection performs backup to avoid backing up our own write txn.
        guard.execute("BEGIN IMMEDIATE")
        try:
            document = snapshot_resources(model, home)
            relocate_providers(document, model, home)
            copy_file(token, home / "credentials/referee.token")
            write_document(home / "serve.json", document)
        finally:
            guard.rollback()


def copy_role_snapshots(source: Path, target: Path) -> None:
    """Validate and exclusively copy stopped role history under the caller's locks."""
    try:
        with role_directory(source) as descriptor:
            names = snapshot_names(descriptor)
            snapshots = tuple(_role_snapshot(source, name) for name in names)
    except FileNotFoundError:
        return
    for snapshot in snapshots:
        write_snapshot(target, snapshot)


def _role_snapshot(database: Path, name: str) -> RoleSnapshot:
    """Unknown files, links, hash damage and mismatched game IDs abort migration."""
    if not name.endswith(".json"):
        raise ValueError("Invalid role snapshot filename")
    snapshot = read_snapshot(database, name.removesuffix(".json"))
    if snapshot is None:
        raise ValueError("Role snapshot disappeared")
    return snapshot
