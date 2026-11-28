"""T24 时间轴边界：委托真实编译、校验版本、只原子写覆盖文件。"""

from pathlib import Path

from pkddz.server.referee_files import (
    directory,
    override_lock,
    read_overrides,
    write_overrides,
)
from pkddz.server.referee_models import Overrides, RefereeError, TimelineSource
from pkddz.store import JsonObject


class RefereeTimeline:
    """不导入未交付 T25；没有真实编译器时明确返回 503。"""

    def __init__(self, source: TimelineSource | None, path: Path) -> None:
        """绑定只读编译器与可信覆盖目录；目录由启动者事先创建。"""
        self._source = source
        self._path = path

    async def read(self, game_id: str) -> JsonObject:
        """取得最终时间轴，存储损坏或编译器未挂载时拒绝伪成功。"""
        with directory(self._path) as descriptor:
            document = read_overrides(descriptor, game_id)
        return await self._render(game_id, document)

    async def save(self, game_id: str, document: Overrides) -> JsonObject:
        """按当前公开 rev 做乐观冲突检查，再发布完整覆盖文件。

        AC-11：只读取真实编译结果并写覆盖目录，不取得 SQLite 写能力。
        compare/render/replace 在同一游戏进程间锁内，失败不发布新覆盖。
        """
        with (
            directory(self._path) as descriptor,
            override_lock(descriptor, game_id),
        ):
            current = read_overrides(descriptor, game_id)
            timeline = await self._render(game_id, current)
            if document.base_rev != timeline["rev"]:
                raise RefereeError(409, "Timeline revision conflict")
            updated = await self._render(game_id, document)
            write_overrides(descriptor, game_id, document)
        return {"rev": updated["rev"]}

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
