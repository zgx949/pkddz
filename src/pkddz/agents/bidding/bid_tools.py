"""agents 层 S1→T20 可信窄桥；领域事实与外层活体预算分开投影。"""

import asyncio
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Literal

from pydantic import TypeAdapter, ValidationError

from pkddz.agents.bidding.bid_models import EmptyBidArgs
from pkddz.agents.runtime.agent_clock import TurnRuntime
from pkddz.agents.runtime.agent_types import AgentFault, ToolInvocation, ToolResult
from pkddz.engine import (
    Budget,
    CallOutcome,
    bid_events,
    bid_game,
    bid_observation,
    bid_reducer,
    bid_state,
)
from pkddz.store import JsonObject, showmatch

__all__ = ["BidPlayerBoundary", "BidToolBinding", "append_bid", "minimum_budget"]
_OBJECT = TypeAdapter(JsonObject)


def minimum_budget(domain: Budget, live: Budget) -> Budget:
    """T11 含本次 reserve；外层收紧不能写回 S1 工具事实或缓存。"""
    return Budget(
        time_left_ms=min(domain.time_left_ms, live.time_left_ms),
        queries_left=min(domain.queries_left, live.queries_left),
        submits_left=min(domain.submits_left, live.submits_left),
    )


def append_bid(
    owner: showmatch.JournalOwner,
    stamp: bid_events.Stamp,
    kind: str,
    payload: JsonObject,
) -> bid_state.BidState:
    """先真实 reducer 草稿验证，再经公开 owner CAS 原子发布。"""
    with owner.mutex:
        owner.validate()
        state = bid_reducer.fold_bid(owner.journal.records)
        batch = bid_game.BidBatch(state, stamp)
        batch.add(kind, payload)
        showmatch.append_showmatch_batch(owner, len(state.records) - 1, batch.records)
        return bid_reducer.fold_bid(owner.journal.records)


@dataclass(frozen=True)
class BidToolBinding:
    """同活体决策的固定身份与唯一 T11 账户，由可信组装注入。"""

    owner: showmatch.JournalOwner
    game: bid_game.BidBoundary
    seat: int
    runtime: TurnRuntime
    stamp: Callable[[], bid_events.Stamp]
    lock: asyncio.Lock
    spending_blocked: Callable[[], bool]
    pending_audit: Callable[[], bool]


class BidPlayerBoundary:
    """仅复用原 PlayerBoundary 生命周期，不提供真人或免计预算入口。"""

    def __init__(self, binding: BidToolBinding) -> None:
        """绑定一个可信 owner/席/decision，禁止更换存活账户。"""
        self.binding = binding
        self.suspension_seq: int | None = None
        state = binding.game.state
        if (state.actor_seat, state.decision_id) != (
            binding.seat,
            binding.runtime.turn_id,
        ):
            raise ValueError("竞叫边界身份不符")

    def rebind(self, binding: BidToolBinding) -> None:
        """同席上一决策已收口后换绑新决策；暂停或旧账户不能绕过。"""
        previous = self.binding
        if binding.runtime is previous.runtime:
            return
        if (
            self.suspension_seq is not None
            or binding.owner is not previous.owner
            or binding.game is not previous.game
            or binding.seat != previous.seat
            or binding.runtime.turn_id <= previous.runtime.turn_id
        ):
            raise ValueError("竞叫边界不可换席或替换未结账户")
        if binding.game.state.decision_id != binding.runtime.turn_id:
            raise ValueError("新账户不是当前已持久决策")
        self.binding = binding

    def execution_scope(self) -> AbstractAsyncContextManager[None]:
        """锁覆盖 prepare/reserve/dispatch/settle；控制在排干后取同一锁。"""
        return self.binding.lock

    def observation(self) -> bid_observation.BidObservation:
        """S1 本人观测形状不变；只在模型外层收紧剩余预算。"""
        binding = self.binding
        view = bid_observation.bid_observation(
            binding.game.state, binding.seat, binding.stamp()
        )
        return view.model_copy(
            update={
                "budget": minimum_budget(view.budget, binding.runtime.budget.snapshot())
            }
        )

    async def prepare(self, call: ToolInvocation) -> ToolResult | None:
        """缓存优先于额度和阶段；新 request 必须经过真实 T11 reserve。"""
        self.binding.owner.validate()
        if call.name == "submit_bid":
            replay = self._replay(call.arguments)
            if replay is not None:
                return self._result(replay)
        state = self.binding.game.state
        if not self._target(state):
            return self._result(bid_state.bid_response(state, "STALE_DECISION"))
        error = bid_state.preflight_bid(state, self.binding.seat, self.binding.stamp())
        if error is not None:
            return self._result(bid_state.bid_response(state, error))
        return None

    def _replay(self, raw: JsonObject) -> JsonObject | None:
        binding = self.binding
        for cache in binding.owner.journal.request_cache:
            if cache.request_id == raw.get("request_id"):
                if (
                    cache.physical_seat != binding.seat
                    or cache.input_digest != showmatch.digest(raw)
                ):
                    return bid_state.bid_response(
                        binding.game.state, "REQUEST_CONFLICT"
                    )
                return _OBJECT.validate_python(showmatch.thaw_json(cache.response))
        return None

    async def dispatch(self, call: ToolInvocation) -> ToolResult:
        """T20 已预留后执行；不再 reserve/commit，也不伪造坏查询事实。"""
        binding = self.binding
        if not self._target(binding.game.state):
            raise ValueError("旧竞叫边界不能执行新决策")
        if call.name == "submit_bid":
            return self._result(
                binding.game.submit(binding.seat, call.arguments, binding.stamp())
            )
        if call.name not in ("get_bid_rules", "get_bid_observation"):
            return _invalid()
        try:
            EmptyBidArgs.model_validate(call.arguments)
        except ValidationError:
            return _invalid()
        tool: Literal["get_bid_rules", "get_bid_observation"] = "get_bid_rules"
        if call.name == "get_bid_observation":
            tool = "get_bid_observation"
        domain = binding.game.query(binding.seat, tool, binding.stamp())
        response = _OBJECT.validate_python(showmatch.thaw_json(domain))
        if tool == "get_bid_observation":
            response = self._outer_query(response)
        return ToolResult(response)

    def _outer_query(self, response: JsonObject) -> JsonObject:
        view = bid_observation.BidObservation.model_validate(response)
        budget = minimum_budget(view.budget, self.binding.runtime.budget.snapshot())
        return view.model_copy(update={"budget": budget}).model_dump(mode="json")

    def _target(self, state: bid_state.BidState) -> bool:
        return (state.decision_id, state.actor_seat) == (
            self.binding.runtime.turn_id,
            self.binding.seat,
        )

    def _result(self, response: JsonObject) -> ToolResult:
        state = self.binding.game.state
        outcome = CallOutcome.SUCCESS
        if response.get("ok") is not True:
            outcome = CallOutcome.PLAYER_FAILURE
        accepted = (
            response.get("ok") is True
            and response.get("decision_id") == self.binding.runtime.turn_id
        )
        return ToolResult(
            response,
            outcome,
            accepted=accepted,
            terminal=state.status in ("STOPPED", "FINISHED"),
        )

    async def fault(self, fault: AgentFault) -> None:
        """玩家责任仅停止表演；绝不造旧 GameForfeited 或正式积分。"""
        binding = self.binding
        async with binding.lock:
            state = binding.game.state
            if self._target(state) and state.status == "ACTIVE":
                append_bid(
                    binding.owner,
                    binding.stamp(),
                    "ShowmatchStopped",
                    {
                        "reason": fault.cause,
                        "fault_physical_seat": binding.seat,
                    },
                )

    async def suspend(
        self, detail: str, *, cause: Literal["provider_error", "manual"]
    ) -> None:
        """只取得本决策新增暂停的归属，不覆盖外部已有暂停。"""
        del detail
        binding = self.binding
        async with binding.lock:
            state = binding.game.state
            if self._target(state) and state.status == "ACTIVE":
                after = binding.game.suspend(binding.stamp(), cause)
                self.suspension_seq = after.suspension_seq

    async def resume(self) -> None:
        """先核验原 T11/费用/审计，再恢复本桥拥有的 S1 暂停。"""
        binding = self.binding
        async with binding.lock:
            state = binding.game.state
            budget = binding.runtime.budget.snapshot()
            if min(budget.time_left_ms, budget.submits_left) == 0:
                raise ValueError("原活体账户已耗尽")
            if not self._target(state) or state.suspension_seq != self.suspension_seq:
                raise ValueError("不是本竞叫边界的暂停")
            binding.game.resume(
                binding.stamp(),
                spending_blocked=binding.spending_blocked(),
                pending_audit=binding.pending_audit(),
            )
            self.suspension_seq = None


def _invalid() -> ToolResult:
    return ToolResult(
        {"ok": False, "error": "INVALID_TOOL_ARGUMENTS"}, CallOutcome.PLAYER_FAILURE
    )
