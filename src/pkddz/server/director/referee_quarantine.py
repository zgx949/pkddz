"""Q021 内存与尽力持久隔离；不自动恢复覆盖或修改事件/冻结 wire。"""

import logging
import os

from pkddz.server.director.referee_files import require_id

_LOGGER = logging.getLogger(__name__)


class OverrideQuarantine:
    """按 game_id 保存可变进程内隔离集合，磁盘故障也不重新放行。"""

    def __init__(self, games: set[str] | None = None) -> None:
        """隔离仅属于一个服务实例；跨实例/重启另检查标记文件。"""
        if games is None:
            games = set()
        self._games = games

    def contains(self, game_id: str, descriptor: int | None = None) -> bool:
        """标记存在、损坏或不可读均隔离；不解析并信任其内容解除状态。"""
        require_id(game_id)
        if game_id in self._games:
            return True
        if descriptor is None:
            return False
        try:
            os.stat(
                f"{game_id}.uncertain.json", dir_fd=descriptor, follow_symlinks=False
            )
        except FileNotFoundError:
            return False
        except OSError:
            _LOGGER.error("Cannot inspect override uncertainty marker")
        self._games.add(game_id)
        return True

    def isolate(self, game_id: str) -> None:
        """先登记内存，随后才尝试任何可能再次 EIO 的标记 IO。"""
        self._games.add(require_id(game_id))
