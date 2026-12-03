"""Arena 账本文件的独占所有权与原子持久化。"""

import fcntl
import os
import stat
import tempfile
from pathlib import Path

from pkddz.server.arena.arena_config import regular_file


class ArenaBudgetError(RuntimeError):
    """账本身份、持久化或预算不可用。"""


class LedgerFile:
    """同时锁定 sidecar 与当前账本 inode，并持续核对可信路径身份。"""

    def __init__(self, path: Path) -> None:
        """固定目录和sidecar身份，取得服务生命周期独占锁。"""
        self.path = path
        self.ledger: int | None = None
        self.stamp: tuple[int, ...] = ()
        self.directory = os.open(
            path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        )
        try:
            self.lock_path = path.with_name(path.name + ".lock")
            self.lock = regular_file(self.lock_path, os.O_RDWR | os.O_CREAT)
        except BaseException:
            os.close(self.directory)
            raise
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BaseException:
            self.close()
            raise

    def load(self) -> int:
        """锁定已有账本并返回只读副本描述符。"""
        descriptor = regular_file(self.path, os.O_RDONLY)
        try:
            # 被移走的 sidecar 不能让第二实例绕过仍活着的账本 inode owner。
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(descriptor)
            raise ArenaBudgetError("Arena ledger ownership unavailable") from None
        except BaseException:
            os.close(descriptor)
            raise
        self.ledger = descriptor
        self.stamp = _stamp(os.fstat(descriptor))
        self.check()
        return os.dup(descriptor)

    def check(self) -> None:
        """核对可信路径与已固定inode，拒绝外部替换。"""
        directory = self.path.parent.stat(follow_symlinks=False)
        pinned = os.fstat(self.directory)
        if not stat.S_ISDIR(directory.st_mode) or _inode(directory) != _inode(pinned):
            raise ValueError("Arena ledger directory identity changed")
        _same_file(self.lock, self.lock_path)
        if self.ledger is not None:
            _same_file(self.ledger, self.path)
            if _stamp(os.fstat(self.ledger)) != self.stamp:
                raise ValueError("Arena ledger content identity changed")
        elif self.path.exists() or self.path.is_symlink():
            raise ValueError("Arena ledger appeared before creation")

    def publish(self, content: str) -> None:
        """持锁原子替换，发布后接管新的已锁定inode。"""
        self.check()
        previous = self.ledger
        self.ledger = _replace(self.path, content)
        self.stamp = _stamp(os.fstat(self.ledger))
        try:
            self.check()
        finally:
            if previous is not None:
                os.close(previous)

    def close(self) -> None:
        """释放本实例拥有的文件与目录描述符。"""
        if self.ledger is not None:
            os.close(self.ledger)
        os.close(self.lock)
        os.close(self.directory)


def _inode(metadata: os.stat_result) -> tuple[int, int]:
    return metadata.st_dev, metadata.st_ino


def _stamp(metadata: os.stat_result) -> tuple[int, ...]:
    return (
        *_inode(metadata),
        metadata.st_size,
        metadata.st_mtime_ns,
        metadata.st_ctime_ns,
    )


def _same_file(descriptor: int, path: Path) -> None:
    actual = path.stat(follow_symlinks=False)
    expected = os.fstat(descriptor)
    if (
        not stat.S_ISREG(actual.st_mode)
        or actual.st_nlink != 1
        or expected.st_nlink != 1
        or _inode(actual) != _inode(expected)
    ):
        raise ValueError("Arena ledger file identity changed")


def ledger_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """严格拒绝重复键，不覆盖旧账本事实。"""
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate Arena ledger key")
        result[key] = value
    return result


def _replace(path: Path, content: str) -> int:
    if path.exists() or path.is_symlink():
        os.close(regular_file(path, os.O_RDONLY))
    descriptor, temporary = tempfile.mkstemp(prefix=".arena-", dir=path.parent)
    temporary_path = Path(temporary)
    try:
        # 新 inode 在发布前已加锁；旧 inode 仅在 owner 接管新 FD 后才关闭。
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with os.fdopen(descriptor, "w", encoding="utf-8", closefd=False) as output:
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
        temporary_path.replace(path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise
    finally:
        temporary_path.unlink(missing_ok=True)
