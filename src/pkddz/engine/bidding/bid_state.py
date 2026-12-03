"""engine 层不可变竞叫状态与纯角色/队列推导，不依赖记录归约器。"""

from dataclasses import replace
from typing import Annotated, Literal

from pydantic import ConfigDict, Field, StrictBool, StrictInt, ValidationError
from pydantic.dataclasses import dataclass

import pkddz.engine.bidding.bid_events as ev
from pkddz.engine.budget import remaining_budget
from pkddz.engine.events import Budget
from pkddz.store import JsonObject, LlmCall, showmatch, showmatch_audit

__all__ = [
    "BidResponse",
    "BidState",
    "Submission",
    "bid_response",
    "bid_rules",
    "budget_at",
    "legal_actions",
    "next_action",
    "preflight_bid",
    "validate_bid_audit",
    "validate_bid_tool",
    "validate_request_started",
    "validate_submission",
]
type Status = Literal[
    "CREATED", "ACTIVE", "SUSPENDED", "LOCKED", "PLAYING", "FINISHED", "STOPPED"
]


@dataclass(frozen=True, config=ConfigDict(strict=True, extra="forbid"))
class BidState:
    """独立不可变私有状态；hands 始终是最初17张，非实时出牌手牌。"""

    header: ev.Header
    records: tuple[ev.BidRecord, ...] = ()
    status: Status = "CREATED"
    phase: ev.Phase | None = None
    deal_attempt: ev.PhysicalSeat = 0
    deal_id: str | None = None
    decision_id: ev.Natural = 0
    actor_seat: ev.PhysicalSeat | None = None
    candidate_seat: ev.PhysicalSeat | None = None
    caller_seat: ev.PhysicalSeat | None = None
    eligible: tuple[bool, bool, bool] = (True, True, True)
    rob_queue: tuple[ev.PhysicalSeat, ...] = ()
    reclaim_used: bool = False
    rob_count: Annotated[StrictInt, Field(ge=0, le=3)] = 0
    hands: ev.Hands | None = None
    bottom: ev.Bottom | None = None
    bottom_revealed: bool = False
    landlord_physical_seat: ev.PhysicalSeat | None = None
    engine_to_physical: ev.Seats | None = None
    resume_status: Status | None = None
    resume_phase: ev.Phase | None = None
    budget: Budget | None = None
    stop_reason: str | None = None
    decision_open: bool = False
    is_void: bool = False
    suspension_seq: ev.Natural | None = None
    prepared: ev.Prepared | None = None
    attached: bool = False


def legal_actions(state: BidState) -> tuple[ev.Action, ev.Action]:
    """返回当前阶段唯一动作对；非竞叫阶段拒绝。"""
    if state.phase == "call":
        return "call", "no_call"
    if state.phase in ("rob", "reclaim"):
        return "rob", "no_rob"
    raise ValueError("当前没有竞叫阶段")


def _require_actor(state: BidState, decision: int, seat: int) -> None:
    if (
        state.status != "ACTIVE"
        or not state.decision_open
        or state.decision_id != decision
        or state.actor_seat != seat
    ):
        raise ValueError("旧决策、错阶段或越席")


def next_action(state: BidState, seat: int, action: ev.Action) -> BidState:
    """推导一个合法动作的下一角色/队列；不信任调用者给出的 after 值。"""
    if type(seat) is not int:
        raise ValueError("seat 不接受 bool")
    _require_actor(state, state.decision_id, seat)
    if action not in legal_actions(state):
        raise ValueError("阶段动作非法")
    if state.phase == "call":
        return _call(state, seat, action)
    return _rob(state, seat, action)


def _call(state: BidState, seat: int, action: ev.Action) -> BidState:
    eligible = list(state.eligible)
    eligible[seat] = False
    queue = tuple(
        (seat + offset) % 3 for offset in (1, 2) if eligible[(seat + offset) % 3]
    )
    actor = None
    if queue:
        actor = queue[0]
    if action == "no_call":
        return replace(
            state,
            eligible=(eligible[0], eligible[1], eligible[2]),
            actor_seat=actor,
            decision_open=False,
        )
    return replace(
        state,
        caller_seat=seat,
        candidate_seat=seat,
        phase="rob",
        rob_queue=queue,
        actor_seat=actor,
        decision_open=False,
    )


def _rob(state: BidState, seat: int, action: ev.Action) -> BidState:
    if action == "no_rob":
        eligible = list(state.eligible)
        eligible[seat] = False
        state = replace(state, eligible=(eligible[0], eligible[1], eligible[2]))
    candidate, count = state.candidate_seat, state.rob_count
    if action == "rob":
        candidate, count = seat, count + 1
    if state.phase == "reclaim":
        return replace(
            state,
            actor_seat=None,
            candidate_seat=candidate,
            rob_count=count,
            reclaim_used=True,
            decision_open=False,
        )
    queue = state.rob_queue[1:]
    phase: ev.Phase = "rob"
    actor = None
    if queue:
        actor = queue[0]
    elif count:
        phase, actor = "reclaim", state.caller_seat
    return replace(
        state,
        candidate_seat=candidate,
        rob_count=count,
        rob_queue=queue,
        phase=phase,
        actor_seat=actor,
        decision_open=False,
    )


class BidResponse(showmatch.ShowModel):
    """首次提交的冻结响应；重复请求精确返回同一个 JSON 形状。"""

    ok: StrictBool
    decision_id: ev.Natural
    accepted_action: ev.Action | None
    error_code: (
        Literal[
            "INPUT_VALIDATION",
            "STALE_DECISION",
            "NOT_YOUR_TURN",
            "WRONG_PHASE",
            "ILLEGAL_BID_ACTION",
            "REQUEST_CONFLICT",
            "GAME_OVER",
            "BUDGET_BLOCKED",
            "REVIEW_REQUIRED",
        ]
        | None
    )
    attempts_left: Annotated[StrictInt, Field(ge=0, le=2)]
    phase_complete: StrictBool


def budget_at(state: BidState, stamp: ev.Stamp) -> Budget | None:
    """从可信比赛时间得到当前预算；暂停必须保持比赛时间冻结。"""
    elapsed = stamp.game_clock_ms - state.records[-1].game_clock_ms
    if elapsed < 0 or (state.status == "SUSPENDED" and elapsed):
        raise ValueError("比赛时间倒退或暂停未冻结")
    if state.budget is None:
        return None
    return remaining_budget(state.budget, elapsed)


def bid_rules() -> JsonObject:
    """固定 bid-v1 规则与预算，不含任何牌组或随机种子。"""
    return {
        "mode_id": "happy-call-rob/v1",
        "play_rules_version": "r1",
        "base": 1,
        "rob_factor": 2,
        "max_redeals": 2,
        "max_rob_count": 3,
        "reclaim_limit": 1,
        "budget_policy": {"time_ms": 120000, "queries": 16, "submits": 2},
        "text": "顺时针叫/不叫；先不叫退出本副。其余席各抢一次；"
        "首叫者被抢后仅一次抢回。"
        "每抢×2；三家不叫至多重发两次，之后停止且不强派地主。",
    }


def bid_response(
    state: BidState,
    error: str | None,
    action: ev.Action | None = None,
    *,
    attempts: int = 0,
) -> JsonObject:
    """创建严格结果副本，不加入内部重复标志。"""
    return BidResponse.model_validate(
        {
            "ok": error is None,
            "decision_id": state.decision_id,
            "accepted_action": action,
            "error_code": error,
            "attempts_left": attempts,
            "phase_complete": error is None,
        }
    ).model_dump(mode="json")


def preflight_bid(state: BidState, seat: int, stamp: ev.Stamp) -> str | None:
    """检查当前阶段、可信席和实时余额；失败不推进决策。"""
    errors = {
        "FINISHED": "GAME_OVER",
        "STOPPED": "GAME_OVER",
        "SUSPENDED": "REVIEW_REQUIRED",
    }
    if state.status != "ACTIVE":
        return errors.get(state.status, "WRONG_PHASE")
    if state.actor_seat != seat:
        return "NOT_YOUR_TURN"
    budget = budget_at(state, stamp)
    if budget is None or min(budget.time_left_ms, budget.submits_left) == 0:
        return "BUDGET_BLOCKED"
    return None


class Submission(showmatch.ShowModel):
    """三字段提交；席身份来自可信边界，不能由模型提供。"""

    decision_id: ev.Positive
    request_id: ev.RequestId
    action: ev.Action


def validate_submission(
    state: BidState, args: JsonObject
) -> tuple[Submission | None, str | None]:
    """验证完整提交、当前 decision 和阶段动作对。"""
    try:
        submission = Submission.model_validate(args)
    except ValidationError:
        return None, "INPUT_VALIDATION"
    if submission.decision_id != state.decision_id:
        return submission, "STALE_DECISION"
    if submission.action not in legal_actions(state):
        return submission, "ILLEGAL_BID_ACTION"
    return submission, None


def validate_bid_audit(state: BidState, payload: ev.Audited) -> BidState:
    """核对完整调用和真实已开放决策的物理身份。"""
    call = LlmCall.model_validate(showmatch.thaw_json(payload.call))
    if showmatch_audit.validate_audit_call(call) != call:
        raise ValueError("审计含未脱敏资料")
    expected = (
        state.header.game_id,
        payload.decision_id,
        payload.physical_seat,
        state.header.roster[payload.physical_seat].participant_id,
    )
    if expected != (call.game_id, call.turn_id, call.seat, call.agent_id):
        raise ValueError("审计身份不符")
    opened = [
        record.typed_payload()
        for record in state.records
        if record.type == "BidDecisionOpened"
    ]
    if not any(
        isinstance(item, ev.DecisionOpened)
        and (item.decision_id, item.actor_seat) == (call.turn_id, call.seat)
        for item in opened
    ):
        raise ValueError("审计引用不存在的决策")
    _audit_reservation(state, call)
    return state


def _audit_reservation(state: BidState, call: LlmCall) -> None:
    request = call.request
    if not isinstance(request, dict):
        raise ValueError("缺少审计请求")
    expected = (
        call.turn_id,
        call.seat,
        request.get("request_id"),
        request.get("attempt_id"),
        request.get("model_id"),
    )
    attempts = (
        record.typed_payload()
        for record in state.records
        if record.type == "BidRequestStarted"
    )
    if not any(
        isinstance(item, ev.RequestStarted)
        and expected
        == (
            item.decision_id,
            item.physical_seat,
            item.request_id,
            item.attempt_id,
            item.model_id,
        )
        for item in attempts
    ):
        raise ValueError("审计没有对应的可信预留钩子")
    _audit_completion(state, request["attempt_id"])


def _audit_completion(state: BidState, attempt: object) -> None:
    audits = (
        record.typed_payload()
        for record in state.records
        if record.type == "BidCallAudited"
    )
    calls = (payload.call for payload in audits if isinstance(payload, ev.Audited))
    for raw in calls:
        previous = LlmCall.model_validate(showmatch.thaw_json(raw)).request
        if isinstance(previous, dict) and previous.get("attempt_id") == attempt:
            raise ValueError("审计 attempt 已完成")


def validate_request_started(state: BidState, payload: ev.RequestStarted) -> None:
    """可信预算预留钩子仅绑定本席配置，拒绝跨席或重复 attempt。"""
    roster = state.header.roster[payload.physical_seat]
    if (
        payload.reservation_key != payload.attempt_id
        or roster.actor_kind != "model"
        or payload.model_id != roster.model_id
    ):
        raise ValueError("预留 attempt 或模型身份不符")
    previous = (
        record.typed_payload()
        for record in state.records
        if record.type == "BidRequestStarted"
    )
    if any(
        isinstance(item, ev.RequestStarted) and item.attempt_id == payload.attempt_id
        for item in previous
    ):
        raise ValueError("attempt 已预留")
    if (
        state.budget is None
        or min(state.budget.time_left_ms, state.budget.submits_left) == 0
    ):
        raise ValueError("无预算禁止新模型请求")


def validate_bid_tool(state: BidState, payload: ev.BidTool) -> None:
    """按完整实际输入验证冻结首次响应，防止篡改 ok 或注入私有查询字段。"""
    response = showmatch.thaw_json(payload.response)
    args = showmatch.thaw_json(payload.args)
    if not isinstance(args, dict) or state.budget is None:
        raise ValueError("工具参数或预算无效")
    if payload.tool == "submit_bid":
        submission, error = validate_submission(state, args)
        action = None
        if error is None and submission is not None:
            action = submission.action
        expected = bid_response(
            state, error, action, attempts=max(0, state.budget.submits_left - 1)
        )
        if response != expected or payload.ok != (error is None):
            raise ValueError("工具响应与实际输入不符")
    elif args or not payload.ok:
        raise ValueError("查询必须为空参数且成功")
    elif payload.tool == "get_bid_rules" and response != bid_rules():
        raise ValueError("查询规则与冻结规则不符")
