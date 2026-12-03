"""server 层审计适配：S1 semantic preflight、原sink持久与共享费用封锁。"""

import sqlite3
from collections.abc import Sequence

from pkddz.agents import ProviderRequest, bid_tools
from pkddz.engine import bid_reducer
from pkddz.server.budget.arena_cost import ArenaLedger
from pkddz.server.showmatch.live.showmatch_runtime import ShowmatchGame
from pkddz.store import (
    LlmCall,
    append_llm_call,
    read_llm_calls,
    showmatch,
    showmatch_audit,
)


class BidAuditSink:
    """同一CallAudit的sidecar后端，绝不先发布后发现坏领域前缀。"""

    def __init__(self, game: ShowmatchGame, ledger: ArenaLedger, seat: int) -> None:
        """只绑定活体资源；不打开新ledger或SQLite。"""
        self.game, self.ledger, self.seat = game, ledger, seat
        self.pending: set[str] = set()
        self.reserved: set[str] = set()
        self.audit_clock = game.stamp().game_clock_ms
        self.sink = showmatch_audit.ShowmatchAuditSink(game.owner, self._clock)

    def _clock(self) -> int:
        return self.audit_clock

    def on_reserved(self, request: ProviderRequest) -> None:
        """预留或不限额调用计数已持久；HTTP前记录真实Started。"""
        self.reserved.add(request.attempt_id)
        state = self.game.bid.state
        bid_tools.append_bid(
            self.game.owner,
            self.game.stamp(),
            "BidRequestStarted",
            {
                "decision_id": state.decision_id,
                "physical_seat": self.seat,
                "request_id": request.request_id,
                "attempt_id": request.attempt_id,
                "model_id": request.model_id,
                "reservation_key": request.attempt_id,
            },
        )

    def read_calls(self, game_id: str) -> tuple[LlmCall, ...]:
        """读取同局已有审计以复用CallAudit原去重。"""
        return self.sink.read_calls(game_id)

    def append_call(self, call: LlmCall, secrets: Sequence[str] = ()) -> int:
        """领域验证先于发布；cap拒无Started不能补造已执行审计。"""
        attempt = _attempt(call)
        if attempt not in self.reserved:
            raise ValueError("未发送的请求没有Started，不写执行审计")
        self.pending.add(attempt)
        try:
            with self.game.owner.mutex:
                self.game.owner.validate()
                safe = showmatch_audit.validate_audit_call(call, secrets)
                state = self.game.bid.state
                self.audit_clock = self.game.stamp().game_clock_ms
                record = showmatch.Record(
                    game_id=call.game_id,
                    seq=len(state.records),
                    ts=call.ts,
                    game_clock_ms=self.audit_clock,
                    type="BidCallAudited",
                    payload={
                        "decision_id": call.turn_id,
                        "physical_seat": call.seat,
                        "seat_space": "physical",
                        "call": safe.model_dump(mode="json"),
                    },
                )
                bid_reducer.apply_bid(state, record)
                seq = self.sink.append_call(safe, secrets)
        except BaseException:
            if attempt in self.reserved:
                self.ledger.uncertain()
            raise
        self.pending.discard(attempt)
        return seq


def _attempt(call: LlmCall) -> str:
    if not isinstance(call.request, dict) or not isinstance(
        call.request.get("attempt_id"), str
    ):
        raise ValueError("审计缺少attempt")
    attempt = call.request["attempt_id"]
    if not isinstance(attempt, str):
        raise ValueError("审计缺少attempt")
    return attempt


class PlayAuditSink:
    """仅新showmatch的SQL审计故障同时封锁共享账本，默认SQL路径不变。"""

    def __init__(
        self, connection: sqlite3.Connection, ledger: ArenaLedger, game_id: str
    ) -> None:
        """借原连接；不改变任何SQL表或调用事实格式。"""
        self.connection, self.ledger, self.game_id = connection, ledger, game_id
        self.pending: set[str] = set()

    def read_calls(self, game_id: str) -> tuple[LlmCall, ...]:
        """原CallAudit仍按attempt核验，不二计费用。"""
        if game_id != self.game_id:
            raise ValueError("审计跨局")
        return tuple(read_llm_calls(self.connection, game_id))

    def append_call(self, call: LlmCall, secrets: Sequence[str] = ()) -> int:
        """已settle但SQL审计失败也uncertain，保留待审计事实。"""
        if call.game_id != self.game_id:
            raise ValueError("审计跨局")
        attempt = _attempt(call)
        self.pending.add(attempt)
        try:
            result = append_llm_call(self.connection, call, secrets=secrets)
        except BaseException:
            self.ledger.uncertain()
            raise
        self.pending.discard(attempt)
        return result
