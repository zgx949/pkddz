"""engine 层连续记录的纯折叠与竞叫事实语义校验。"""

from collections.abc import Sequence
from dataclasses import replace

import pkddz.engine.bidding.bid_events as ev
from pkddz.engine.bidding.bid_observation import canonical_play, query_result
from pkddz.engine.bidding.bid_state import (
    BidState,
    Submission,
    _require_actor,
    legal_actions,
    next_action,
    validate_bid_audit,
    validate_bid_tool,
    validate_request_started,
)
from pkddz.engine.budget import remaining_budget
from pkddz.engine.events import Budget
from pkddz.store import showmatch

__all__ = ["apply_bid", "fold_bid"]
_INITIAL = Budget(time_left_ms=120000, queries_left=16, submits_left=2)
_TERMINAL = ("STOPPED", "FINISHED")


def fold_bid(records: Sequence[showmatch.Record]) -> BidState:
    """从 seq0 全量归约，不重新生成牌组或重建活体预算账户。"""
    state = None
    for record in records:
        state = apply_bid(state, record)
    if state is None:
        raise ValueError("空竞叫日志")
    if _awaiting_action(state):
        raise ValueError("成功提交缺少同批动作事实")
    return state


def _awaiting_action(state: BidState) -> bool:
    last = state.records[-1].typed_payload()
    return isinstance(last, ev.BidTool) and last.tool == "submit_bid" and last.ok


def apply_bid(state: BidState | None, raw: showmatch.Record) -> BidState:
    """验证同局、连续序号、时间及 payload 后返回独立冻结状态。"""
    record = ev.parse_record(raw)
    payload = record.typed_payload()
    if state is None:
        if not isinstance(payload, ev.Created) or record.seq != 0:
            raise ValueError("首条必须创建")
        if payload.header.game_id != record.game_id:
            raise ValueError("创建局身份不符")
        return BidState(payload.header, records=(record,))
    state = _tick(state, record)
    updated = _transition(state, payload, record)
    return replace(updated, records=(*state.records, record))


def _tick(state: BidState, record: ev.BidRecord) -> BidState:
    last = state.records[-1]
    if record.game_id != state.header.game_id or record.seq != last.seq + 1:
        raise ValueError("跨局或 seq 缺口")
    if _awaiting_action(state) and record.type != "BidActionAccepted":
        raise ValueError("成功工具之后必须紧邻接受动作")
    delta = record.game_clock_ms - last.game_clock_ms
    if delta < 0 or (state.status == "SUSPENDED" and delta != 0):
        raise ValueError("比赛时间倒退或暂停时推进")
    if state.budget is not None and state.status == "ACTIVE":
        return replace(state, budget=remaining_budget(state.budget, delta))
    return state


def _transition(state: BidState, payload: ev.Payload, record: ev.BidRecord) -> BidState:
    if isinstance(payload, ev.Audited):
        return validate_bid_audit(state, payload)
    if state.status in _TERMINAL:
        raise ValueError("终态不能追加领域事实")
    if isinstance(payload, (ev.DealStarted, ev.DecisionOpened, ev.Voided, ev.Locked)):
        updated = _progress(state, payload, record)
    elif isinstance(payload, (ev.Suspended, ev.Resumed, ev.Stopped)):
        updated = _control(state, payload, record)
    elif isinstance(payload, (ev.Prepared, ev.Attached, ev.Finished)):
        updated = _bridge(state, payload, record)
    elif isinstance(payload, (ev.BidTool, ev.ActionAccepted, ev.RequestStarted)):
        updated = _decision(state, payload)
    else:
        raise ValueError("不能重复创建")
    return updated


def _progress(
    state: BidState,
    payload: ev.DealStarted | ev.DecisionOpened | ev.Voided | ev.Locked,
    record: ev.BidRecord,
) -> BidState:
    if isinstance(payload, ev.DealStarted):
        return _deal(state, payload)
    if isinstance(payload, ev.DecisionOpened):
        return _open(state, payload, record)
    if isinstance(payload, ev.Voided):
        if (
            state.status != "ACTIVE"
            or state.actor_seat is not None
            or state.candidate_seat is not None
            or state.is_void
            or payload.deal_attempt != state.deal_attempt
        ):
            raise ValueError("尚未全不叫")
        return replace(state, is_void=True)
    return _lock(state, payload)


def _lock(state: BidState, payload: ev.Locked) -> BidState:
    if (
        state.status != "ACTIVE"
        or state.actor_seat is not None
        or state.is_void
        or state.candidate_seat is None
    ):
        raise ValueError("尚未完成竞叫")
    landlord = state.candidate_seat
    expected = (
        (landlord, (landlord + 1) % 3, (landlord + 2) % 3),
        state.rob_count,
        state.bottom,
        state.deal_attempt,
        landlord,
    )
    if expected != (
        payload.engine_to_physical,
        payload.rob_count,
        payload.bottom,
        payload.deal_attempt,
        payload.landlord_physical_seat,
    ):
        raise ValueError("地主映射或底牌冲突")
    return replace(
        state,
        status="LOCKED",
        phase=None,
        bottom_revealed=True,
        landlord_physical_seat=landlord,
        engine_to_physical=payload.engine_to_physical,
        budget=None,
    )


def _deal(state: BidState, payload: ev.DealStarted) -> BidState:
    if state.status not in ("CREATED", "ACTIVE"):
        raise ValueError("暂停或终态禁止发牌")
    attempt = 0
    if state.is_void:
        attempt = state.deal_attempt + 1
    elif state.status != "CREATED":
        raise ValueError("不可重新发牌")
    if attempt > state.header.max_redeals or payload.deal_attempt != attempt:
        raise ValueError("超出重发上限或副号错误")
    deal = state.header.dealset_json.deals[attempt]
    first = (state.header.first_caller + attempt) % 3
    deal_id = f"{state.header.dealset_id}:{attempt}"
    if (payload.hands, payload.bottom, payload.first_actor, payload.deal_id) != (
        deal.hands,
        deal.bottom,
        first,
        deal_id,
    ):
        raise ValueError("发牌与已录规范牌组不符")
    return replace(
        state,
        status="ACTIVE",
        phase="call",
        deal_attempt=attempt,
        deal_id=deal_id,
        actor_seat=first,
        eligible=(True, True, True),
        hands=deal.hands,
        bottom=deal.bottom,
        is_void=False,
        decision_open=False,
        budget=None,
    )


def _open(
    state: BidState, payload: ev.DecisionOpened, record: ev.BidRecord
) -> BidState:
    if (
        state.status != "ACTIVE"
        or state.decision_open
        or state.actor_seat is None
        or state.is_void
    ):
        raise ValueError("不可开启决策")
    if (
        payload.actor_seat,
        payload.phase,
        payload.decision_id,
        payload.legal_actions,
        payload.budget,
        payload.deadline_ms,
    ) != (
        state.actor_seat,
        state.phase,
        state.decision_id + 1,
        legal_actions(state),
        _INITIAL,
        record.game_clock_ms + _INITIAL.time_left_ms,
    ):
        raise ValueError("决策身份、阶段或预算错误")
    return replace(
        state,
        decision_id=payload.decision_id,
        decision_open=True,
        budget=payload.budget,
    )


def _decision(
    state: BidState, payload: ev.BidTool | ev.ActionAccepted | ev.RequestStarted
) -> BidState:
    _require_actor(state, payload.decision_id, payload.physical_seat)
    if isinstance(payload, ev.RequestStarted):
        validate_request_started(state, payload)
        return state
    if isinstance(payload, ev.BidTool):
        return _tool(state, payload)
    if not state.records or state.records[-1].type != "BidToolCalled":
        raise ValueError("动作缺少同批工具事实")
    tool = state.records[-1].typed_payload()
    if not isinstance(tool, ev.BidTool) or not tool.ok or tool.tool != "submit_bid":
        raise ValueError("动作缺少成功提交")
    submitted = Submission.model_validate_json(
        showmatch.canonical_json(showmatch.thaw_json(tool.args))
    )
    if (submitted.decision_id, submitted.request_id, submitted.action) != (
        payload.decision_id,
        payload.request_id,
        payload.action,
    ):
        raise ValueError("动作与工具输入不符")
    updated = next_action(state, payload.physical_seat, payload.action)
    if (payload.deal_attempt, payload.candidate_after, payload.rob_count_after) != (
        state.deal_attempt,
        updated.candidate_seat,
        updated.rob_count,
    ):
        raise ValueError("动作 after 值冲突")
    return updated


def _tool(state: BidState, payload: ev.BidTool) -> BidState:
    validate_bid_tool(state, payload)
    if payload.tool == "get_bid_observation":
        previous = state.records[-1]
        expected = query_result(
            state,
            payload.physical_seat,
            payload.tool,
            ev.Stamp(ts=previous.ts, game_clock_ms=previous.game_clock_ms),
        )
        if showmatch.thaw_json(payload.response) != expected:
            raise ValueError("查询观测与本人投影不符")
    budget = state.budget
    if budget is None or budget.time_left_ms == 0:
        raise ValueError("预算耗尽")
    queries, submits = budget.queries_left, budget.submits_left
    if payload.tool == "submit_bid":
        submits -= 1
    else:
        queries -= 1
    if min(queries, submits) < 0:
        raise ValueError("工具配额耗尽")
    return replace(
        state,
        budget=Budget(
            time_left_ms=budget.time_left_ms, queries_left=queries, submits_left=submits
        ),
    )


def _control(
    state: BidState,
    payload: ev.Suspended | ev.Resumed | ev.Stopped,
    record: ev.BidRecord,
) -> BidState:
    if isinstance(payload, ev.Stopped):
        if payload.reason in ("manual", "all_no_call_limit"):
            if payload.fault_physical_seat is not None:
                raise ValueError("无责任停止不能指定责任席")
        elif (
            state.status != "ACTIVE" or payload.fault_physical_seat != state.actor_seat
        ):
            raise ValueError("责任停止不是当前活动席")
        if payload.reason == "all_no_call_limit" and not (
            state.is_void and state.deal_attempt == state.header.max_redeals
        ):
            raise ValueError("未达到重发上限")
        return replace(
            state,
            status="STOPPED",
            stop_reason=payload.reason,
            phase=None,
            actor_seat=None,
            decision_open=False,
        )
    if isinstance(payload, ev.Resumed):
        return _resume(state, payload)
    return _suspend(state, payload, record)


def _resume(state: BidState, payload: ev.Resumed) -> BidState:
    if (
        state.status != "SUSPENDED"
        or state.resume_status is None
        or payload.suspension_seq != state.suspension_seq
    ):
        raise ValueError("不是当前暂停")
    if (
        state.budget is not None
        and min(state.budget.time_left_ms, state.budget.submits_left) == 0
    ):
        raise ValueError("无剩余预算不能恢复")
    return replace(
        state,
        status=state.resume_status,
        phase=state.resume_phase,
        resume_status=None,
        resume_phase=None,
    )


def _suspend(state: BidState, payload: ev.Suspended, record: ev.BidRecord) -> BidState:
    if state.status not in ("ACTIVE", "LOCKED", "PLAYING"):
        raise ValueError("当前不可暂停")
    if state.status == "ACTIVE" and not state.decision_open:
        raise ValueError("未收口的动作批不能暂停")
    if payload.play_turn_id is not None and state.status != "PLAYING":
        raise ValueError("非出牌阶段不能暂停出牌回合")
    decision = None
    if state.decision_open:
        decision = state.decision_id
    if (payload.phase, payload.decision_id, payload.remaining_budget) != (
        state.phase,
        decision,
        state.budget,
    ):
        raise ValueError("暂停预算或身份不符")
    if payload.decision_id is not None and payload.play_turn_id is not None:
        raise ValueError("暂停双阶段身份冲突")
    return replace(
        state,
        status="SUSPENDED",
        resume_status=state.status,
        resume_phase=state.phase,
        suspension_seq=record.seq,
    )


def _bridge(
    state: BidState,
    payload: ev.Prepared | ev.Attached | ev.Finished,
    record: ev.BidRecord,
) -> BidState:
    if isinstance(payload, ev.Prepared):
        if state.status != "LOCKED" or state.prepared is not None:
            raise ValueError("不可重复准备")
        if (payload.deal_id, payload.engine_to_physical) != (
            state.deal_id,
            state.engine_to_physical,
        ):
            raise ValueError("准备映射不符")
        expected = canonical_play(
            state, ev.Stamp(ts=record.ts, game_clock_ms=record.game_clock_ms)
        )
        if (payload.canonical_digest, showmatch.thaw_json(payload.engine_seat_map)) != (
            expected.canonical_digest,
            expected.game.seat_map,
        ):
            raise ValueError("准备不是实际 canonical facts")
        return replace(state, prepared=payload)
    if isinstance(payload, ev.Attached):
        if (
            state.status != "LOCKED"
            or state.prepared is None
            or state.prepared.canonical_digest != payload.canonical_digest
        ):
            raise ValueError("挂接摘要冲突")
        return replace(state, status="PLAYING", attached=True)
    if state.status != "PLAYING":
        raise ValueError("尚未挂接出牌")
    return replace(state, status="FINISHED")
