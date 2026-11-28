"""agents 工具的局级非本回合配额恢复，只消费可信 ToolCalled/TurnStarted 事实。"""

from pydantic import ValidationError

from pkddz.agents.tool_models import SubmitActionArgs
from pkddz.engine import (
    Budget,
    GameBoundaryError,
    GameState,
    OffTurnQueries,
    Seat,
    ToolCalled,
    TurnStarted,
)


def validate_remaining(state: GameState, remaining: Budget) -> None:
    """新绑定/恢复账户不得超过当前回合事实允许的余额，不静默恢复全额。"""
    turn = state.turn
    if turn is None:
        raise GameBoundaryError("恢复账户需要当前回合事实")
    calls = [event for event in state.events if isinstance(event, ToolCalled)]
    own = [
        event
        for event in calls
        if event.payload.turn_id == turn.payload.turn_id
        and event.payload.seat == turn.payload.seat
    ]
    submits = sum(event.payload.tool == "submit_action" for event in own)
    queries = len(own) - submits
    initial = turn.payload.budget
    if (
        remaining.queries_left > initial.queries_left - queries
        or remaining.submits_left > initial.submits_left - submits
        or remaining.time_left_ms > initial.time_left_ms
    ):
        raise GameBoundaryError("恢复账户余额超出真实回合调用事实")


def restore_off_turn(state: GameState) -> dict[Seat, OffTurnQueries]:
    """恢复每局每座位10次额度；重建会话或运行时不能清零已落盘调用。"""
    used = dict.fromkeys(Seat, 0)
    active = None
    for event in state.events:
        if isinstance(event, TurnStarted):
            active = event.payload.seat
        if isinstance(event, ToolCalled) and event.payload.seat != active:
            used[event.payload.seat] += 1
    return {seat: _restore(used[seat]) for seat in Seat}


def _restore(used: int) -> OffTurnQueries:
    account = OffTurnQueries()
    for number in range(used):
        call_id = f"restored-off-turn-{number}"
        account.reserve(call_id)
        account.commit(call_id, reason="已持久化非本回合查询")
    return account


def restore_input_failures(state: GameState) -> set[tuple[Seat, str]]:
    """安全输入失败不进 action_requests；由已持久化失败事实恢复其已知终态。"""
    failures: set[tuple[Seat, str]] = set()
    for event in state.events:
        request = _input_request(event)
        if request is not None:
            failures.add(request)
    return failures


def _input_request(event: object) -> tuple[Seat, str] | None:
    if (
        not isinstance(event, ToolCalled)
        or event.payload.tool != "submit_action"
        or event.payload.ok
    ):
        return None
    args = event.payload.model_dump(mode="json")["args"]
    if not isinstance(args, dict) or not isinstance(args.get("request_id"), str):
        return None
    try:
        SubmitActionArgs.model_validate(args)
    except ValidationError:
        return event.payload.seat, args["request_id"]
    return None
