"""T24 本机文件 IO：目录 fd、拒绝 symlink、覆盖原子发布与版本互斥。"""

import fcntl
import json
import os
import re
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from pydantic import ValidationError

from pkddz.server.referee_models import Overrides, RefereeError

_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}\Z")
_HASH = re.compile(r"[0-9a-f]{64}\Z")


def require_id(value: str) -> str:
    """拒绝分隔符、点路径及无界 ID；只返回验证后的原值。"""
    if _IDENTIFIER.fullmatch(value) is None:
        raise RefereeError(422, "Invalid resource id")
    return value


@contextmanager
def directory(path: Path) -> Iterator[int]:
    """绑定可信目录 inode；末级 symlink 和非目录一律拒绝。"""
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        yield descriptor
    finally:
        os.close(descriptor)


def _read(descriptor: int, name: str) -> bytes:
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    source = os.open(name, flags, dir_fd=descriptor)
    with os.fdopen(source, "rb") as stream:
        metadata = os.fstat(stream.fileno())
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise RefereeError(404, "Resource not found")
        return stream.read()


def read_audio(path: Path, key: str, allowed: frozenset[str]) -> bytes:
    """只读取白名单内的 SHA256 WAV；返回已打开 inode 的内容，防 TOCTOU。"""
    if _HASH.fullmatch(key) is None or key not in allowed:
        raise RefereeError(404, "Audio not found")
    try:
        with directory(path) as descriptor:
            return _read(descriptor, f"{key}.wav")
    except OSError as error:
        raise RefereeError(404, "Audio not found") from error


def read_overrides(descriptor: int, game_id: str) -> Overrides | None:
    """读取冻结覆盖结构；缺文件是基础版，坏文件/链接不伪装为空覆盖。"""
    require_id(game_id)
    try:
        raw = _read(descriptor, f"{game_id}.json")
    except FileNotFoundError:
        return None
    try:
        return Overrides.model_validate_json(raw)
    except ValidationError as error:
        raise RefereeError(503, "Invalid stored overrides") from error


@contextmanager
def override_lock(descriptor: int, game_id: str) -> Iterator[None]:
    """进程间锁覆盖 compare/read/replace；独立游戏互不阻塞。"""
    require_id(game_id)
    flags = os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK
    lock = os.open(f".{game_id}.lock", flags, 0o600, dir_fd=descriptor)
    try:
        if not stat.S_ISREG(os.fstat(lock).st_mode):
            raise RefereeError(503, "Invalid override lock")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    except BlockingIOError as error:
        raise RefereeError(409, "Overrides are being updated") from error
    finally:
        os.close(lock)


def write_overrides(descriptor: int, game_id: str, document: Overrides) -> None:
    """写临时文件、fsync、原子 replace；失败时原覆盖仍可读，不触及 SQLite。"""
    require_id(game_id)
    temporary = f".override-{uuid4().hex}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    target = os.open(temporary, flags, 0o600, dir_fd=descriptor)
    try:
        _write_document(target, document)
        os.replace(
            temporary, f"{game_id}.json", src_dir_fd=descriptor, dst_dir_fd=descriptor
        )
        os.fsync(descriptor)
    finally:
        _remove_staging(descriptor, temporary)


def _write_document(descriptor: int, document: Overrides) -> None:
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        json.dump(document.model_dump(mode="json"), stream, ensure_ascii=False)
        stream.flush()
        os.fsync(stream.fileno())


def _remove_staging(descriptor: int, temporary: str) -> None:
    try:
        os.unlink(temporary, dir_fd=descriptor)
    except FileNotFoundError:
        return
