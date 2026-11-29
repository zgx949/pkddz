"""store 层的版本化旁路日志、不可变 JSON 和独占原子写入边界。"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import stat
import threading
import uuid
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StrictInt,
    TypeAdapter,
    field_serializer,
    field_validator,
    model_validator,
)

from pkddz.store.models import JsonObject, StoreError, utc_timestamp

__all__ = [
    "FrozenJson",
    "Journal",
    "JournalOwner",
    "JsonModel",
    "Record",
    "RequestCache",
    "ShowModel",
    "append_showmatch_batch",
    "canonical_json",
    "create_showmatch_journal",
    "digest",
    "freeze_json",
    "read_showmatch_journal",
    "thaw_json",
]
type FrozenJson = (
    bool | int | float | str | tuple[FrozenJson, ...] | Mapping[str, FrozenJson] | None
)
type Natural = Annotated[StrictInt, Field(ge=0)]
type Physical = Annotated[StrictInt, Field(ge=0, le=2)]
type Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
_JSON = TypeAdapter(JsonValue)
_FROZEN = TypeAdapter(FrozenJson)
_OBJECT = TypeAdapter(JsonObject)
_JSON_FIELDS = ("payload", "response", "args", "call", "engine_seat_map")
_REQUEST_LIMIT = 64
_FLAGS = os.O_NOFOLLOW | os.O_CLOEXEC


def canonical_json(value: JsonValue) -> str:
    """编码有限 JSON 的确定规范文本；拒绝 NaN/Infinity。"""
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def digest(value: JsonValue) -> str:
    """返回规范 JSON UTF-8 字节的 SHA256。"""
    return hashlib.sha256(canonical_json(value).encode()).hexdigest()


def freeze_json(value: JsonValue) -> FrozenJson:
    """复制并递归冻结 JSON，拒绝非有限数。"""
    canonical_json(value)
    if isinstance(value, dict):
        return MappingProxyType({key: freeze_json(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(freeze_json(item) for item in value)
    return value


def thaw_json(value: FrozenJson) -> JsonValue:
    """导出独立 JSON 副本，不共享可变引用。"""
    if isinstance(value, Mapping):
        return {key: thaw_json(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [thaw_json(item) for item in value]
    return value


class ShowModel(BaseModel):
    """新叶共享的严格冻结字段边界；整数字段单独使用 StrictInt。"""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class JsonModel(ShowModel):
    """带任意有限 JSON 字段的递归冻结模型。"""

    @field_validator(*_JSON_FIELDS, mode="plain", check_fields=False)
    @classmethod
    def prepare_json(cls, value: object) -> FrozenJson:
        """先验证 JSON，再复制原始容器。"""
        if isinstance(value, (Mapping, tuple)):
            value = thaw_json(_FROZEN.validate_python(value))
        return freeze_json(_JSON.validate_python(value))

    @field_serializer(*_JSON_FIELDS, check_fields=False)
    def serialize_json(self, value: FrozenJson) -> JsonValue:
        """保持磁盘 JSON 形状。"""
        return thaw_json(value)


class Record(JsonModel):
    """容器信封；store 不解释 engine 事件 payload 的领域语义。"""

    format: Literal["pkddz-showmatch-record/v1"] = "pkddz-showmatch-record/v1"
    game_id: Annotated[str, Field(min_length=1)]
    seq: Natural
    ts: str
    game_clock_ms: Natural
    type: Annotated[str, Field(min_length=1)]
    payload: FrozenJson

    @field_validator("ts")
    @classmethod
    def timestamp(cls, value: str) -> str:
        """仅接受显式 UTC 时间。"""
        utc_timestamp(value)
        return value

    @model_validator(mode="after")
    def object_payload(self) -> Record:
        """事件 payload 必须为对象。"""
        if not isinstance(self.payload, Mapping):
            raise ValueError("payload 必须为 JSON 对象")
        return self


class RequestCache(JsonModel):
    """与首次工具事实原子发布的稳定请求键和冻结结果。"""

    physical_seat: Physical
    request_id: Annotated[str, Field(min_length=1, max_length=64)]
    input_digest: Digest
    response: FrozenJson
    record_seq: Natural


class Journal(ShowModel):
    """连续同局日志；首版 capabilities 恒空，不签发真人令牌。"""

    format: Literal["pkddz-showmatch-journal/v1"] = "pkddz-showmatch-journal/v1"
    records: Annotated[tuple[Record, ...], Field(min_length=1)]
    request_cache: tuple[RequestCache, ...] = ()
    capabilities: tuple[()] = ()

    @model_validator(mode="after")
    def validate_prefix(self) -> Journal:
        """核对连续序号、局身份和可由首次工具事实恢复的索引。"""
        first = self.records[0]
        if first.type != "ShowmatchCreated":
            raise ValueError("缺少创建事实")
        seen: set[str] = set()
        for seq, record in enumerate(self.records):
            if record.seq != seq or record.game_id != first.game_id:
                raise ValueError("日志跨局或 seq 不连续")
        for cache in self.request_cache:
            _validate_cache(self.records, cache, seen)
            seen.add(cache.request_id)
        required = {record.seq for record in self.records if _cached_submit(record)}
        if required != {cache.record_seq for cache in self.request_cache}:
            raise ValueError("首次提交事实缺少幂等索引")
        return self


def _cached_submit(record: Record) -> bool:
    if record.type != "BidToolCalled" or not isinstance(record.payload, Mapping):
        return False
    args = record.payload.get("args")
    if record.payload.get("tool") != "submit_bid" or not isinstance(args, Mapping):
        return False
    key = args.get("request_id")
    return isinstance(key, str) and 1 <= len(key) <= _REQUEST_LIMIT


def _validate_cache(
    records: tuple[Record, ...], cache: RequestCache, seen: set[str]
) -> None:
    if cache.request_id in seen or cache.record_seq >= len(records):
        raise ValueError("重复请求键或无对应事实")
    record = records[cache.record_seq]
    payload = _OBJECT.validate_python(thaw_json(record.payload))
    args = _OBJECT.validate_python(payload.get("args"))
    if record.type != "BidToolCalled" or payload.get("tool") != "submit_bid":
        raise ValueError("缓存必须引用提交工具事实")
    expected = (
        payload.get("physical_seat"),
        args.get("request_id"),
        digest(args),
        payload.get("response"),
    )
    actual = (
        cache.physical_seat,
        cache.request_id,
        cache.input_digest,
        thaw_json(cache.response),
    )
    if expected != actual:
        raise ValueError("请求缓存与首次事实冲突")


def _directory(path: Path, expected: int | None = None) -> int:
    current = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY | _FLAGS)
    try:
        for part in path.parts[1:]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | _FLAGS, dir_fd=current)
            os.close(current)
            current = child
        if expected is not None and os.fstat(current) != os.fstat(expected):
            raise StoreError("目录身份已改变")
    except (OSError, ValueError):
        os.close(current)
        raise
    return current


def _identity(fd: int, directory: int, name: str) -> None:
    opened = os.fstat(fd)
    named = os.stat(name, dir_fd=directory, follow_symlinks=False)
    if (
        not stat.S_ISREG(opened.st_mode)
        or opened.st_nlink != 1
        or (opened.st_dev, opened.st_ino) != (named.st_dev, named.st_ino)
    ):
        raise StoreError("日志或锁身份已改变")


def _read_at(directory: int, name: str) -> Journal:
    fd = os.open(name, os.O_RDONLY | _FLAGS, dir_fd=directory)
    with os.fdopen(fd, "r", encoding="utf-8") as stream:
        _identity(stream.fileno(), directory, name)
        data = stream.read()
        _identity(stream.fileno(), directory, name)
    journal = Journal.model_validate_json(data)
    if canonical_json(journal.model_dump(mode="json")) != data:
        raise StoreError("日志不是严格规范 JSON")
    return journal


def read_showmatch_journal(path: Path) -> Journal:
    """只读安全前缀；不创建锁、不修复、不恢复写者。"""
    target = path.absolute()
    directory = _directory(target.parent)
    try:
        return _read_at(directory, target.name)
    except ValueError:
        failure = StoreError("日志内容无效")
    finally:
        os.close(directory)
    raise failure from None


class JournalOwner:
    """活体写者租约；持有目录 FD、稳定锁 inode 和当前日志前缀。"""

    def __init__(self, path: Path, journal: Journal) -> None:
        """只创建新日志；现有文件禁止重新获取写权，失败关闭租约。"""
        self.path = path.absolute()
        self._directory = _directory(self.path.parent)
        self._lock_name = self.path.name + ".lock"
        self.mutex = threading.RLock()
        self._closed = False
        self._lock_fd = -1
        self._inode: tuple[int, int] | None = None
        self.journal = Journal.model_validate_json(journal.model_dump_json())
        try:
            self._create()
        except (OSError, ValueError):
            self.close()
            raise

    def _create(self) -> None:
        flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | _FLAGS
        self._lock_fd = os.open(self._lock_name, flags, 0o600, dir_fd=self._directory)
        fcntl.flock(self._lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            os.stat(self.path.name, dir_fd=self._directory, follow_symlinks=False)
        except FileNotFoundError:
            self._publish(self.journal)
            return
        raise StoreError("现有日志只能 history_readonly")

    def _guard(self) -> None:
        if self._closed:
            raise StoreError("写者已封闭")
        _identity(self._lock_fd, self._directory, self._lock_name)
        if self._inode is not None:
            info = os.stat(
                self.path.name, dir_fd=self._directory, follow_symlinks=False
            )
            if (info.st_dev, info.st_ino) != self._inode or info.st_nlink != 1:
                raise StoreError("日志 inode 已改变")
        os.close(_directory(self.path.parent, self._directory))

    def validate(self) -> Journal:
        """串行只读核验活体、路径身份与规范磁盘前缀；失败封闭，不发布文件。"""
        with self.mutex:
            try:
                self._guard()
                if _read_at(self._directory, self.path.name) != self.journal:
                    raise StoreError("持久前缀已改变")
                return self.journal
            except (OSError, ValueError):
                self.close()
                failure = StoreError("日志验证失败")
        raise failure from None

    def _publish(self, journal: Journal) -> None:
        name = self.path.name + "." + uuid.uuid4().hex + ".tmp"
        self._guard()
        fd = os.open(
            name,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | _FLAGS,
            0o600,
            dir_fd=self._directory,
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(canonical_json(journal.model_dump(mode="json")))
                stream.flush()
                os.fsync(stream.fileno())
            self._guard()
            os.replace(
                name,
                self.path.name,
                src_dir_fd=self._directory,
                dst_dir_fd=self._directory,
            )
            info = os.stat(
                self.path.name, dir_fd=self._directory, follow_symlinks=False
            )
            self._inode = info.st_dev, info.st_ino
            os.fsync(self._directory)
        finally:
            if os.path.lexists(self.path.parent / name):
                os.unlink(name, dir_fd=self._directory)

    def append(
        self,
        expected_seq: int,
        records: Sequence[Record],
        request_cache: Sequence[RequestCache] = (),
    ) -> Journal:
        """串行 CAS 发布完整追加批；任一存储失败封闭，不报告成功。"""
        with self.mutex:
            try:
                self.validate()
                last_seq = self.journal.records[-1].seq
                if type(expected_seq) is not int or expected_seq != last_seq:
                    raise StoreError("旧日志游标")
                updated = Journal(
                    records=(*self.journal.records, *records),
                    request_cache=(*self.journal.request_cache, *request_cache),
                )
                self._publish(updated)
                self.journal = Journal.model_validate_json(updated.model_dump_json())
                return self.journal
            except (OSError, ValueError):
                self.close()
                raise

    def close(self) -> None:
        """释放本租约 FD；不删除锁文件，重启仅允许读取。"""
        with self.mutex:
            if not self._closed:
                self._closed = True
                if self._lock_fd >= 0:
                    os.close(self._lock_fd)
                os.close(self._directory)


def create_showmatch_journal(path: Path, created: Record) -> JournalOwner:
    """原子创建 seq0 日志并取得唯一活体 owner。"""
    return JournalOwner(path, Journal(records=(created,)))


def append_showmatch_batch(
    owner: JournalOwner,
    expected_seq: int,
    records: Sequence[Record],
    request_cache: Sequence[RequestCache] = (),
) -> Journal:
    """通过活体租约原子追加；读者不能借路径获得写能力。"""
    return owner.append(expected_seq, records, request_cache)
