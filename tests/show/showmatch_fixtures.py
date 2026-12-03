"""纯本地真实S1/TurnRuntime工具闭包；只操作pytest所属目录。"""

import asyncio
from itertools import count

from tests.agents.tooling.tool_support import Clock

from pkddz.agents import DriverPolicy, RetryPolicy
from pkddz.agents.bidding import bid_tools
from pkddz.agents.runtime.agent_clock import TurnRuntime
from pkddz.agents.runtime.agent_execution import ToolExecution, queue_tool
from pkddz.agents.runtime.agent_retry import RetryRunner
from pkddz.agents.runtime.agent_submission import BID_SUBMISSION
from pkddz.agents.runtime.agent_types import ToolInvocation
from pkddz.engine.bidding import bid_events, bid_game
from pkddz.store import showmatch
from pkddz.tournament import canonical_bytes, create_dealset, dealset_id

STAMP = bid_events.Stamp(ts="2026-11-29T00:00:00Z", game_clock_ms=0)


def header(seed="s2", *, game_id="showmatch-fixture"):
    """Header只用于可信组装，不交给模型。"""
    deals = create_dealset(seed, 3)
    return bid_events.Header(
        game_id=game_id,
        seed_text=seed,
        dealset_id=dealset_id(deals),
        dealset_json=bid_events.DealSet.model_validate_json(canonical_bytes(deals)),
        first_caller=bid_events.first_caller(seed),
        roster=tuple(
            bid_events.RosterSeat(
                physical_seat=seat,
                participant_id=f"actor-{seat}",
                actor_kind="bot",
                provider="greedy_bot",
                model_id=None,
                display_name=f"选手{seat}",
            )
            for seat in range(3)
        ),
        game_cap_usd="1.00",
        model_config_digest="0" * 64,
    )


class BidTable:
    """真实JournalOwner/BidBoundary/唯一T11/RetryRunner，不替代核心生命周期。"""

    def __init__(self, path, *, initial=None, seed="s2"):
        """创建独立sidecar和当前决策账户。"""
        self.clock = Clock()
        self.owner = showmatch.create_showmatch_journal(
            path, bid_game.create_bid_record(header(seed), STAMP)
        )
        self.game = bid_game.BidBoundary(self.owner)
        self.game.start(STAMP)
        self.runtime = TurnRuntime(self.game.state.decision_id, self.clock, initial)
        self.lock = asyncio.Lock()
        self.gate = bid_tools.BidPlayerBoundary(self.binding())
        self.ids = count()
        self.runner = RetryRunner(
            self.runtime, self.gate, RetryPolicy(max_attempts=1), no_wait
        )
        self.execution = ToolExecution(self.runner, self.new_id)

    def binding(self):
        """同决策始终返回同一个活体账户。"""
        return bid_tools.BidToolBinding(
            self.owner,
            self.game,
            self.game.state.actor_seat,
            self.runtime,
            self.stamp,
            self.lock,
            lambda: False,
            lambda: False,
        )

    def stamp(self):
        """使用同一注入时钟。"""
        last = self.game.state.records[-1].game_clock_ms
        if self.game.state.status == "SUSPENDED":
            return bid_events.Stamp(ts=STAMP.ts, game_clock_ms=last)
        elapsed = 120000 - self.runtime.budget.snapshot().time_left_ms
        return bid_events.Stamp(ts=STAMP.ts, game_clock_ms=max(last, elapsed))

    def new_id(self):
        """确定性内部attempt身份。"""
        return f"id-{next(self.ids)}"

    async def execute(self, name, arguments=None):
        """经真实queue/reserve/dispatch/commit。"""
        if arguments is None:
            arguments = {}
        queued = queue_tool(
            ToolInvocation(self.new_id(), name, arguments),
            self.runtime.turn_id,
            self.new_id,
            submission_binding=BID_SUBMISSION,
        )
        return await self.execution.execute(queued)

    def close(self):
        """关闭本测试的sidecar lease。"""
        self.owner.close()


async def no_wait(_milliseconds):
    """离线测试没有真实退避睡眠。"""


def policy():
    """有限且无真实退避的原DriverPolicy。"""
    return DriverPolicy(RetryPolicy(max_attempts=1), no_wait)
