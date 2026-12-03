"""T24 时间轴边界：委托真实编译、校验版本、只原子写覆盖文件。"""

import json
import logging
import os
from pathlib import Path
from uuid import uuid4

from pkddz.server.director.referee_backups import BackupAuthority
from pkddz.server.director.referee_files import (
    OverrideWriteError,
    directory,
    override_lock,
    read_overrides,
    write_overrides,
)
from pkddz.server.director.referee_models import (
    Overrides,
    OverrideUncertainError,
    RefereeError,
    TimelineSource,
)
from pkddz.server.director.referee_quarantine import OverrideQuarantine
from pkddz.store import JsonObject

_LOGGER = logging.getLogger(__name__)


class RefereeTimeline:
    """不导入未交付 T25；没有真实编译器时明确返回 503。"""

    def __init__(
        self,
        source: TimelineSource | None,
        path: Path,
        quarantine: OverrideQuarantine | None = None,
        authority: BackupAuthority | None = None,
    ) -> None:
        """绑定只读编译器与可信覆盖目录；目录由启动者事先创建。"""
        self._source = source
        self._path = path
        if quarantine is None:
            quarantine = OverrideQuarantine()
        self._quarantine = quarantine
        self._authority = authority

    def check(self, game_id: str) -> None:
        """资源/编辑语义检查前先执行 Q021 隔离，不能被其他后端错误降级。"""
        self._guard(game_id)
        with directory(self._path) as descriptor:
            self._guard(game_id, descriptor)

    async def read(self, game_id: str) -> JsonObject:
        """取得最终时间轴，存储损坏或编译器未挂载时拒绝伪成功。"""
        self._guard(game_id)
        with directory(self._path) as descriptor, override_lock(descriptor, game_id):
            self._guard(game_id, descriptor)
            document = read_overrides(descriptor, game_id, self._authority)
        return await self._render(game_id, document)

    async def save(self, game_id: str, document: Overrides) -> JsonObject:
        """按当前公开 rev 做乐观冲突检查，再发布完整覆盖文件。

        AC-11：只读取真实编译结果并写覆盖目录，不取得 SQLite 写能力。
        compare/render/replace 在同一游戏进程间锁内，失败不发布新覆盖。
        """
        self._guard(game_id)
        with (
            directory(self._path) as descriptor,
            override_lock(descriptor, game_id),
        ):
            self._guard(game_id, descriptor)
            current = read_overrides(descriptor, game_id, self._authority)
            timeline = await self._render(game_id, current)
            if document.base_rev != timeline["rev"]:
                raise RefereeError(409, "Timeline revision conflict")
            updated = await self._render(game_id, document)
            try:
                write_overrides(descriptor, game_id, document, self._authority)
            except OverrideWriteError as error:
                if error.uncertain:
                    self._isolate(descriptor, game_id, error)
                    raise OverrideUncertainError() from error
                raise
        return {"rev": updated["rev"]}

    def _guard(self, game_id: str, descriptor: int | None = None) -> None:
        if self._quarantine.contains(game_id, descriptor):
            raise OverrideUncertainError()

    def _isolate(
        self, descriptor: int, game_id: str, error: OverrideWriteError
    ) -> None:
        self._quarantine.isolate(game_id)
        try:
            _write_marker(descriptor, game_id)
        except OSError as marker_error:
            # 同时保留原始发布、恢复、标记故障，HTTP 只给 Q021 固定文本。
            error.recovery = (*error.recovery, marker_error)
            _LOGGER.error(
                "Override uncertainty marker failed: %s", type(marker_error).__name__
            )

    async def _render(self, game_id: str, document: Overrides | None) -> JsonObject:
        if self._source is None:
            raise RefereeError(503, "Timeline compiler unavailable")
        timeline = await self._source.read(game_id, document)
        revision = timeline.get("rev")
        if timeline.get("game_id") != game_id or type(revision) is not int:
            raise RefereeError(503, "Invalid trusted timeline")
        if revision < 1:
            raise RefereeError(503, "Invalid trusted timeline revision")
        if document is not None and revision != document.base_rev + 1:
            raise RefereeError(503, "Invalid trusted timeline revision")
        return timeline


def _write_marker(descriptor: int, game_id: str) -> None:
    temporary = f".uncertain-{uuid4().hex}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    target = os.open(temporary, flags, 0o600, dir_fd=descriptor)
    try:
        with os.fdopen(target, "w", encoding="utf-8") as stream:
            json.dump(
                {
                    "game_id": game_id,
                    "state": "uncertain",
                    "reason": "rollback_failed",
                },
                stream,
            )
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(
            temporary,
            f"{game_id}.uncertain.json",
            src_dir_fd=descriptor,
            dst_dir_fd=descriptor,
        )
        os.fsync(descriptor)
    finally:
        _remove_marker_stage(descriptor, temporary)


def _remove_marker_stage(descriptor: int, temporary: str) -> None:
    try:
        os.unlink(temporary, dir_fd=descriptor)
    except FileNotFoundError:
        return
