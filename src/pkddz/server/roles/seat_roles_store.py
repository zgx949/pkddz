"""Private exclusive role sidecars; reads never create or repair history."""

import os
import stat
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from uuid import uuid4

from pkddz.server.director.referee_files import require_id
from pkddz.server.roles.seat_roles import RoleSnapshot

DIRECTORY = "seat-role-snapshots"
MAX_BYTES = 32768


@contextmanager
def role_directory(database: Path, *, create: bool = False) -> Iterator[int]:
    """Open every ancestor with NOFOLLOW, pin the private child using dir_fd."""
    parent = _open_path(database.absolute().parent)
    try:
        if create:
            with suppress(FileExistsError):
                os.mkdir(DIRECTORY, mode=0o700, dir_fd=parent)
        child = os.open(
            DIRECTORY, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent
        )
        try:
            _private(child, directory=True)
            yield child
        finally:
            os.close(child)
    finally:
        os.close(parent)


def _open_path(path: Path) -> int:
    descriptor = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.parts[1:]:
            following = os.open(
                part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor
            )
            os.close(descriptor)
            descriptor = following
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


def _private(descriptor: int, *, directory: bool = False) -> None:
    info = os.fstat(descriptor)
    valid = stat.S_ISREG(info.st_mode)
    if directory:
        valid = stat.S_ISDIR(info.st_mode)
    if not valid or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
        raise ValueError("Role sidecar must be private and owned")


def read_snapshot(database: Path, game_id: str) -> RoleSnapshot | None:
    """Only a truly absent child/directory falls back to historical defaults."""
    require_id(game_id)
    try:
        with role_directory(database) as directory:
            return _read(directory, game_id)
    except FileNotFoundError:
        return None


def _read(directory: int, game_id: str) -> RoleSnapshot:
    descriptor = os.open(
        game_id + ".json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory
    )
    with os.fdopen(descriptor, "rb") as stream:
        _private(stream.fileno())
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Role snapshot oversized")
    result = RoleSnapshot.model_validate_json(raw)
    if result.game_id != game_id:
        raise ValueError("Role snapshot game mismatch")
    return result


def write_snapshot(database: Path, snapshot: RoleSnapshot) -> None:
    """fsync then exclusive hardlink publication: no overwrite and no partial JSON."""
    require_id(snapshot.game_id)
    with role_directory(database, create=True) as directory:
        temporary = f".roles-{uuid4().hex}.tmp"
        descriptor = os.open(
            temporary,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
            dir_fd=directory,
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                stream.write(snapshot.model_dump_json())
                stream.flush()
                os.fsync(stream.fileno())
            os.link(
                temporary,
                snapshot.game_id + ".json",
                src_dir_fd=directory,
                dst_dir_fd=directory,
                follow_symlinks=False,
            )
            os.fsync(directory)
        finally:
            os.unlink(temporary, dir_fd=directory)


def snapshot_names(descriptor: int) -> tuple[str, ...]:
    """List a pinned private directory without reopening a path or following links."""
    with os.scandir(descriptor) as entries:
        return tuple(entry.name for entry in entries)
