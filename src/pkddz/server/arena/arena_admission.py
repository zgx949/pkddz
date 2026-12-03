"""server 层唯一会话准入；普通 Arena 与 showmatch 共享同一锁和槽。"""

import asyncio
from collections.abc import Callable

from pkddz.server.director.referee_models import RefereeError


class SessionAdmission:
    """服务实例拥有的单槽；strict_errors 只由 showmatch opt-in 打开。"""

    def __init__(self, *, strict_errors: bool = False) -> None:
        """不使用全局锁，跨入口必须注入同一对象。"""
        self.lock = asyncio.Lock()
        self.closing = False
        self.strict_errors = strict_errors
        self.owner_id: str | None = None
        self.probe: Callable[[], str] | None = None
        self.before_spending: Callable[[], None] | None = None

    def require_idle(self) -> None:
        """调用方已持共享锁；error/paused/初始化与未确认取消均占槽。"""
        if self.closing:
            raise RefereeError(503, "Arena unavailable")
        if self.owner_id is None:
            return
        if self.probe is None:
            raise RefereeError(409, "Arena game active")
        try:
            status = self.probe()
        except LookupError:
            if self.strict_errors:
                raise RefereeError(409, "Arena game active") from None
            status = "stopped"
        if status not in ("finished", "stopped"):
            raise RefereeError(409, "Arena game active")
        self.release(self.owner_id)

    def claim(self, game_id: str, status: Callable[[], str]) -> None:
        """锁内在首次持久写前保留归属，取消和失败不能遗失。"""
        self.require_idle()
        self.owner_id, self.probe = game_id, status

    def release(self, game_id: str) -> None:
        """仅归属匹配的显式终止或已确认终局可释放。"""
        if self.owner_id == game_id:
            self.owner_id, self.probe = None, None

    def check_spending(self) -> None:
        """启动/付费准入对账；历史 GET 不调用，也没有解封入口。"""
        if self.before_spending is not None:
            self.before_spending()
