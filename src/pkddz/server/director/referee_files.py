"""T24 本机文件 IO：目录 fd、拒绝 symlink、覆盖原子发布与版本互斥。"""

import errno
import fcntl
import json
import logging
import os
import re
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from pydantic import ValidationError

from pkddz.server.director.referee_backups import BackupAuthority, BackupSlot
from pkddz.server.director.referee_models import Overrides, RefereeError

_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}\Z")
_HASH = re.compile(r"[0-9a-f]{64}\Z")
_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class _Backup:
    name: str | None = None
    identity: tuple[int, int] | None = None


class OverrideWriteError(OSError):
    """保留原始故障及有界恢复诊断；不把本机路径/异常输入写入 HTTP。"""

    def __init__(
        self,
        original: OSError,
        backup: _Backup,
        *,
        uncertain: bool = False,
        recovery: tuple[OSError, ...] = (),
    ) -> None:
        """记录发布失败和所有恢复/清理错误，不以二次故障掩盖原故障。"""
        super().__init__("Override write failed")
        self.original = original
        self.recovery = recovery
        self.uncertain = uncertain
        self.had_backup = backup.name is not None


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


def read_overrides(
    descriptor: int, game_id: str, authority: BackupAuthority | None = None
) -> Overrides | None:
    """读取冻结覆盖结构；缺文件是基础版，坏文件/链接不伪装为空覆盖。"""
    require_id(game_id)
    try:
        if authority is None:
            raw = _read_unlinked_override(descriptor, game_id)
        else:
            raw = authority.read(descriptor, game_id)
    except FileNotFoundError:
        return None
    try:
        return Overrides.model_validate_json(raw)
    except ValidationError as error:
        raise RefereeError(503, "Invalid stored overrides") from error


def _read_unlinked_override(descriptor: int, game_id: str) -> bytes:
    try:
        return _read(descriptor, f"{game_id}.json")
    except RefereeError as error:
        # 覆盖目标存在但不能验证，不冒充不存在；匿名媒体仍保留原来的严格 404。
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


def write_overrides(
    descriptor: int,
    game_id: str,
    document: Overrides,
    authority: BackupAuthority | None = None,
) -> None:
    """Q021：发布同步失败则恢复旧 inode；不可核验的恢复必须隔离。

    仅保证当前运行时可见回滚；恢复后的目录 fsync 失败不证明崩溃持久性。
    调用方须持有同局锁，GET 也遵守此锁，不观察备份/回滚中间状态。
    """
    require_id(game_id)
    temporary = _stage_document(descriptor, document)
    backup = _replace_document(descriptor, game_id, temporary, authority)
    try:
        os.fsync(descriptor)
    except OSError as error:
        raise _restore(descriptor, game_id, backup, error) from error
    errors: list[OSError] = []
    _release_backup(descriptor, backup, errors, authority)


def _stage_document(descriptor: int, document: Overrides) -> str:
    temporary = f".override-{uuid4().hex}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    target = os.open(temporary, flags, 0o600, dir_fd=descriptor)
    try:
        _write_document(target, document)
    except OSError as error:
        errors: list[OSError] = []
        _cleanup_stage(descriptor, temporary, errors)
        raise OverrideWriteError(error, _Backup(), recovery=tuple(errors)) from error
    return temporary


def _replace_document(
    descriptor: int, game_id: str, temporary: str, authority: BackupAuthority | None
) -> _Backup:
    backup = _Backup()
    try:
        backup = _backup(descriptor, game_id, authority)
        os.replace(
            temporary, f"{game_id}.json", src_dir_fd=descriptor, dst_dir_fd=descriptor
        )
    except OSError as error:
        errors: list[OSError] = []
        _cleanup_stage(descriptor, temporary, errors)
        _release_backup(descriptor, backup, errors, authority)
        raise OverrideWriteError(error, backup, recovery=tuple(errors)) from error
    return backup


def _backup(
    descriptor: int, game_id: str, authority: BackupAuthority | None
) -> _Backup:
    target = f"{game_id}.json"
    try:
        metadata = os.stat(target, dir_fd=descriptor, follow_symlinks=False)
    except FileNotFoundError:
        return _Backup()
    if not stat.S_ISREG(metadata.st_mode):
        raise OSError(errno.EIO, "Invalid override inode")
    if authority is None and metadata.st_nlink != 1:
        raise OSError(errno.EIO, "Unverified override hard link")
    name = f".override-{game_id}-{uuid4().hex}.bak"
    if authority is not None:
        authority.reserve(descriptor, BackupSlot(game_id, name, metadata))
    os.link(
        target,
        name,
        src_dir_fd=descriptor,
        dst_dir_fd=descriptor,
        follow_symlinks=False,
    )
    return _Backup(name, (metadata.st_dev, metadata.st_ino))


def _restore(
    descriptor: int, game_id: str, backup: _Backup, original: OSError
) -> OverrideWriteError:
    _LOGGER.error(
        "Override publication directory sync failed: %s errno=%s",
        type(original).__name__,
        original.errno,
    )
    errors: list[OSError] = []
    try:
        _restore_visible(descriptor, game_id, backup)
        _verify_restored(descriptor, game_id, backup)
    except OSError as error:
        errors.append(error)
        _LOGGER.error(
            "Override visible rollback failed: %s errno=%s",
            type(error).__name__,
            error.errno,
        )
        return OverrideWriteError(
            original, backup, uncertain=True, recovery=tuple(errors)
        )
    try:
        os.fsync(descriptor)
    except OSError as error:
        errors.append(error)
        _LOGGER.error(
            "Override rollback visible; directory durability failed: %s",
            type(error).__name__,
        )
    return OverrideWriteError(original, backup, recovery=tuple(errors))


def _restore_visible(descriptor: int, game_id: str, backup: _Backup) -> None:
    target = f"{game_id}.json"
    if backup.name is None:
        os.unlink(target, dir_fd=descriptor)
        return
    os.replace(backup.name, target, src_dir_fd=descriptor, dst_dir_fd=descriptor)


def _verify_restored(descriptor: int, game_id: str, backup: _Backup) -> None:
    try:
        metadata = os.stat(f"{game_id}.json", dir_fd=descriptor, follow_symlinks=False)
    except FileNotFoundError:
        if backup.identity is None:
            return
        raise
    if (metadata.st_dev, metadata.st_ino) != backup.identity:
        raise OSError(errno.EIO, "Override rollback verification failed")


def _release_backup(
    descriptor: int,
    backup: _Backup,
    errors: list[OSError],
    authority: BackupAuthority | None,
) -> None:
    if backup.name is None:
        return
    try:
        os.unlink(backup.name, dir_fd=descriptor)
        if authority is not None:
            authority.discard(descriptor, backup.name)
    except OSError as error:
        errors.append(error)
        _LOGGER.error(
            "Override backup retained after cleanup failure: %s", type(error).__name__
        )


def _cleanup_stage(descriptor: int, temporary: str, errors: list[OSError]) -> None:
    try:
        _remove_staging(descriptor, temporary)
    except OSError as error:
        errors.append(error)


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
