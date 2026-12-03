"""server 层 showmatch 活体归属：一个 owner、每 decision 一个原 T11。"""

import asyncio
import stat
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from pkddz.agents import BaseAgent, TurnRuntime, bid_tools
from pkddz.engine import GameState, MillisecondClock, bid_events, bid_game, bid_reducer
from pkddz.server.runtime.public_banter import PublicBanter
from pkddz.server.showmatch.showmatch_models import ShowmatchCreate
from pkddz.store import showmatch


@dataclass(frozen=True)
class ShowmatchClock:
    """可信单调时钟和 UTC；不保存或接触任何模型凭证。"""

    raw: MillisecondClock
    utc: Callable[[], str]


class ShowmatchGame:
    """只由新建活体创建，历史读取绝不构造此对象。"""

    def __init__(self, owner: showmatch.JournalOwner, clock: ShowmatchClock) -> None:
        """保留 Task/账户/SDK 历史强归属，错误时不丢引用。"""
        self.owner = owner
        self.clock = clock
        self.bid = bid_game.BidBoundary(owner)
        self.banter = PublicBanter()
        self.lock = asyncio.Lock()
        self.turns: dict[int, TurnRuntime] = {}
        self.boundaries: dict[int, bid_tools.BidPlayerBoundary] = {}
        self.agents: dict[int, BaseAgent] = {}
        self.task: asyncio.Task[None] | None = None
        self.play_task: asyncio.Task[GameState] | None = None
        self.ready = asyncio.Event()
        self.error: str | None = None
        self.notice: str | None = None
        self.failure: BaseException | None = None
        self.holding = False
        self.closing = False
        self.active: TurnRuntime | None = None
        self.origin = owner.journal.records[-1].game_clock_ms
        self.play_clock = self.origin

    @property
    def game_id(self) -> str:
        """真实同局 ID，不因重发/桥接而更换。"""
        return self.owner.journal.records[0].game_id

    def turn(self) -> TurnRuntime:
        """只为本活体当前已开放 decision 建立一次真实账户。"""
        state = self.bid.state
        if not state.decision_open or state.budget is None:
            raise ValueError("没有开放竞叫决策")
        if state.decision_id not in self.turns:
            self.turns[state.decision_id] = TurnRuntime(
                state.decision_id, self.clock.raw, state.budget
            )
            self.origin = state.records[-1].game_clock_ms
        self.active = self.turns[state.decision_id]
        return self.active

    def stamp(self) -> bid_events.Stamp:
        """用原 T11 计费时间投影比赛钟，暂停不推进且平台退款不倒退。"""
        state = self.bid.state
        last = state.records[-1].game_clock_ms
        now = max(last, self.play_clock)
        if state.status == "SUSPENDED":
            return bid_events.Stamp(ts=self.clock.utc(), game_clock_ms=last)
        if self.active is not None and state.status == "ACTIVE":
            initial_ms = 120000
            elapsed = initial_ms - self.active.budget.snapshot().time_left_ms
            now = max(now, self.origin + elapsed)
        return bid_events.Stamp(ts=self.clock.utc(), game_clock_ms=now)

    def status(self) -> str:
        """error 优先保持准入，done 不等于已确认停止或终局。"""
        if self.error is not None:
            return "error"
        state = self.bid.state
        return {
            "SUSPENDED": "paused",
            "FINISHED": "finished",
            "STOPPED": "stopped",
        }.get(state.status, "running")

    def binding(
        self, blocked: Callable[[], bool], pending: Callable[[], bool]
    ) -> bid_tools.BidToolBinding:
        """固定物理席/原账户/同一执行锁，模型不能注入身份。"""
        state = self.bid.state
        if state.actor_seat is None:
            raise ValueError("缺少当前竞叫席")
        return bid_tools.BidToolBinding(
            self.owner,
            self.bid,
            state.actor_seat,
            self.turn(),
            self.stamp,
            self.lock,
            blocked,
            pending,
        )

    def require_resume(self) -> None:
        """恢复只查原账户，不从 S1余量补建或补足 T11。"""
        if self.active is not None:
            budget = self.active.budget.snapshot()
            if min(budget.time_left_ms, budget.submits_left) == 0:
                raise ValueError("原活体账户已耗尽")


@dataclass
class ShowmatchOpening:
    """首次写入前的完整归属；没有journal时不构造Game或候选游标。"""

    game_id: str
    request: ShowmatchCreate
    cap: Decimal
    path: Path
    stage: str = "allocated"
    owner: showmatch.JournalOwner | None = None
    game: ShowmatchGame | None = None
    failure: BaseException | None = None
    block_failure: BaseException | None = None
    uncertain: bool = False
    blocking_confirmed: bool = False
    stopped: bool = False
    namespace: tuple[int, int] | None = None

    def anchor(self) -> None:
        """记录可信目录身份；失败发生在首次持久动作之前。"""
        self.namespace = directory_identity(self.path.parent)

    def journal_unconfirmed(self) -> bool:
        """仅无可验证磁盘journal时允许null；SQL故障不能抹掉真实游标。"""
        try:
            bid_reducer.fold_bid(showmatch.read_showmatch_journal(self.path).records)
        except (OSError, ValueError):
            return True
        return False

    def metadata(self) -> tuple[str, str | None]:
        """只读已登记归属，错误和手停不依赖可损坏的journal读取。"""
        if self.stopped:
            return "stopped", None
        if self.failure is not None:
            return "error", "Showmatch initialization failed"
        if self.game is not None:
            return self.game.status(), self.game.error or self.game.notice
        return "running", None

    def fail(self, error: BaseException) -> None:
        """保留原异常与已取得资源；启动Task封门但不丢引用。"""
        self.failure = error
        self.uncertain = self.stage in ("ledger", "journal", "start")
        if self.game is not None:
            self.game.failure, self.game.error = (
                error,
                "Showmatch initialization failed",
            )
            self.game.holding = True

    def close(self) -> None:
        """调用者已排干Tasks并关SDK；幂等关闭确实取得的writer。"""
        if self.owner is not None:
            self.owner.close()


def directory_identity(path: Path) -> tuple[int, int]:
    """拒绝symlink目录，显式控制只对原命名空间证明资源缺席。"""
    identity = path.lstat()
    if not stat.S_ISDIR(identity.st_mode):
        raise ValueError("Showmatch directory unavailable")
    return identity.st_dev, identity.st_ino
