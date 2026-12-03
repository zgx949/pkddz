"""N2 覆盖备份授权凭据：按目录/inode/内容认证，不能凭文件名放宽硬链接。"""

import errno
import hashlib
import hmac
import json
import os
import re
import stat
from dataclasses import dataclass
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from pkddz.server.director.referee_models import RefereeError

_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
_MAX_PROOF_BYTES = 4096
_DOMAIN = b"pkddz-override-backup-ownership-v1"
type Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


@dataclass(frozen=True)
class BackupSlot:
    """本实现将占用的确切备份名与已校验目标元数据。"""

    game_id: str
    name: str
    metadata: os.stat_result


class _Proof(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    version: Literal[1] = 1
    game_id: str
    backup_name: str
    directory_device: int
    directory_inode: int
    target_device: int
    target_inode: int
    content_sha256: Digest
    mac: Digest


def _payload(proof: _Proof) -> bytes:
    value = proof.model_dump(exclude={"mac"})
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


class BackupAuthority:
    """以已加载裁判秘密派生独立域密钥，授权精确备份槽；不写出秘密。

    重新组装/启动需同一可信凭证；换密钥或凭据损坏时无法认证，继续 fail-closed。
    凭据先于硬链接写入并 file fsync，签名还绑定旧内容，授权槽不会允许任意 inode。
    """

    def __init__(self, referee_token: str) -> None:
        """从启动边界的既有秘密派生内部认证密钥，无新配置或 wire。"""
        self._key = hmac.digest(referee_token.encode(), _DOMAIN, "sha256")

    def reserve(self, descriptor: int, slot: BackupSlot) -> None:
        """在创建硬链接前授权确切槽位；授权写入失败则根本不创建链接。"""
        content, metadata = self._backup_input(descriptor, slot.game_id)
        if _identity(metadata) != _identity(slot.metadata):
            raise OSError(errno.EIO, "Override target changed")
        directory = os.fstat(descriptor)
        proof = _Proof(
            game_id=slot.game_id,
            backup_name=slot.name,
            directory_device=directory.st_dev,
            directory_inode=directory.st_ino,
            target_device=metadata.st_dev,
            target_inode=metadata.st_ino,
            content_sha256=hashlib.sha256(content).hexdigest(),
            mac="0" * 64,
        )
        proof = proof.model_copy(update={"mac": self._mac(proof)})
        _write_proof(descriptor, slot.name + ".owner.json", proof)

    def read(self, descriptor: int, game_id: str) -> bytes:
        """覆盖专用读取：每个额外硬链接都须有有效授权，媒体不经过此出口。"""
        content, _ = self._read_target(descriptor, game_id)
        return content

    def discard(self, descriptor: int, backup_name: str) -> None:
        """仅在备份链接已经释放后移除授权；释放失败必须保留授权。"""
        try:
            os.unlink(backup_name + ".owner.json", dir_fd=descriptor)
        except FileNotFoundError:
            return

    def _mac(self, proof: _Proof) -> str:
        return hmac.digest(self._key, _payload(proof), "sha256").hex()

    def _backup_input(
        self, descriptor: int, game_id: str
    ) -> tuple[bytes, os.stat_result]:
        try:
            return self._read_target(descriptor, game_id)
        except RefereeError as error:
            # 写入前目标变更走现有 IO 失败清理路径，不泄漏已创建的 staging 文件。
            raise OSError(errno.EIO, "Invalid override backup source") from error

    def _read_target(
        self, descriptor: int, game_id: str
    ) -> tuple[bytes, os.stat_result]:
        source = os.open(f"{game_id}.json", _FLAGS, dir_fd=descriptor)
        with os.fdopen(source, "rb") as stream:
            metadata = os.fstat(stream.fileno())
            if not stat.S_ISREG(metadata.st_mode):
                raise RefereeError(503, "Invalid stored overrides")
            content = stream.read()
            self._check_links(descriptor, BackupSlot(game_id, "", metadata), content)
            if _stable_metadata(os.fstat(stream.fileno())) != _stable_metadata(
                metadata
            ):
                raise RefereeError(503, "Override target changed")
        return content, metadata

    def _check_links(self, descriptor: int, slot: BackupSlot, content: bytes) -> None:
        if slot.metadata.st_nlink == 1:
            return
        digest = hashlib.sha256(content).hexdigest()
        owned = sum(
            self._matches(descriptor, slot, name, digest)
            for name in os.listdir(descriptor)
        )
        if slot.metadata.st_nlink != owned + 1:
            raise RefereeError(503, "Unverified override hard link")

    def _matches(
        self, descriptor: int, slot: BackupSlot, name: str, digest: str
    ) -> bool:
        pattern = (
            rf"\.override-{re.escape(slot.game_id)}-[0-9a-f]{{32}}\.bak.owner.json"
        )
        if re.fullmatch(pattern, name) is None:
            return False
        try:
            proof = _read_proof(descriptor, name)
            return self._valid_proof(descriptor, slot, proof, name, digest)
        except (OSError, ValidationError):
            return False

    def _valid_proof(
        self, descriptor: int, slot: BackupSlot, proof: _Proof, name: str, digest: str
    ) -> bool:
        directory = os.fstat(descriptor)
        values_match = (
            proof.game_id == slot.game_id,
            proof.backup_name + ".owner.json" == name,
            (proof.directory_device, proof.directory_inode) == _identity(directory),
            (proof.target_device, proof.target_inode) == _identity(slot.metadata),
            proof.content_sha256 == digest,
            hmac.compare_digest(proof.mac, self._mac(proof)),
        )
        if not all(values_match):
            return False
        return _same_backup(descriptor, proof.backup_name, slot.metadata)


def _identity(metadata: os.stat_result) -> tuple[int, int]:
    return metadata.st_dev, metadata.st_ino


def _stable_metadata(metadata: os.stat_result) -> tuple[int, ...]:
    # 读取本身可以更新 atime；链接数/身份/内容修改时间变化才使证明失效。
    return (
        metadata.st_dev,
        metadata.st_ino,
        metadata.st_nlink,
        metadata.st_size,
        metadata.st_mtime_ns,
        metadata.st_ctime_ns,
    )


def _same_backup(descriptor: int, name: str, target: os.stat_result) -> bool:
    backup = os.open(name, _FLAGS, dir_fd=descriptor)
    try:
        metadata = os.fstat(backup)
        return (
            stat.S_ISREG(metadata.st_mode)
            and _identity(metadata) == _identity(target)
            and metadata.st_nlink == target.st_nlink
        )
    finally:
        os.close(backup)


def _read_proof(descriptor: int, name: str) -> _Proof:
    source = os.open(name, _FLAGS, dir_fd=descriptor)
    with os.fdopen(source, "rb") as stream:
        metadata = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(metadata.st_mode)
            or metadata.st_nlink != 1
            or metadata.st_size > _MAX_PROOF_BYTES
        ):
            raise OSError("Invalid backup ownership proof")
        return _Proof.model_validate_json(stream.read(_MAX_PROOF_BYTES))


def _write_proof(descriptor: int, name: str, proof: _Proof) -> None:
    temporary = f".backup-proof-{uuid4().hex}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    source = os.open(temporary, flags, 0o600, dir_fd=descriptor)
    try:
        with os.fdopen(source, "w", encoding="utf-8") as stream:
            stream.write(proof.model_dump_json())
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, name, src_dir_fd=descriptor, dst_dir_fd=descriptor)
    finally:
        _remove_proof_stage(descriptor, temporary)


def _remove_proof_stage(descriptor: int, name: str) -> None:
    try:
        os.unlink(name, dir_fd=descriptor)
    except FileNotFoundError:
        return
