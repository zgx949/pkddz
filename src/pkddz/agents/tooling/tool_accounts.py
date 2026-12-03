"""agents 工具的局级非本回合配额恢复，只消费可信 ToolCalled/TurnStarted 事实。"""

import sqlite3
from collections.abc import Mapping

from pkddz.agents.audit.agent_messages import safe_json
from pkddz.agents.tooling.tool_input import KnownInputFailureError
from pkddz.engine import (
    ActionPlayed,
    ActionRejected,
    Budget,
    GameBoundaryError,
    GameState,
    OffTurnQueries,
    Seat,
    ToolCalled,
    TurnStarted,
)
from pkddz.store import read_action_request

_REQUEST_LIMIT = 64
_ENVELOPE_ERROR = "持久输入失败封套结构不一致，拒绝恢复"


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


def restore_input_failures(
    state: GameState, connection: sqlite3.Connection
) -> set[tuple[Seat, str]]:
    """仅恢复引擎权威失败封套，并交叉核验不存在动作/业务缓存。"""
    failures: set[tuple[Seat, str]] = set()
    for event in state.events:
        request = _input_request(event)
        if request is not None:
            _check_input_terminal(state, connection, request[1])
            failures.add(request)
    return failures


def _input_request(event: object) -> tuple[Seat, str] | None:
    if (
        not isinstance(event, ToolCalled)
        or event.payload.tool != "submit_action"
        or event.payload.ok is not False
    ):
        return None
    args = event.payload.args
    if not isinstance(args, Mapping) or args.get("failure_kind") != "input_validation":
        return None
    request_id = _envelope_request_id(args)
    if request_id is None:
        return None
    return event.payload.seat, request_id


def _envelope_request_id(args: Mapping[str, object]) -> str | None:
    if set(args) != {"failure_kind", "request_id", "input"}:
        raise GameBoundaryError(_ENVELOPE_ERROR)
    request_id = args["request_id"]
    if not isinstance(request_id, str) or not _safe_input_id(request_id):
        return None
    source = args["input"]
    if not isinstance(source, Mapping) or source.get("request_id") != request_id:
        raise GameBoundaryError(_ENVELOPE_ERROR)
    return request_id


def _safe_input_id(request_id: str) -> bool:
    return (
        0 < len(request_id) <= _REQUEST_LIMIT
        and safe_json(request_id, ()) == request_id
    )


def check_input_owner(
    failures: set[tuple[Seat, str]], seat: Seat, request_id: str
) -> None:
    """可信输入失败终态优先于实时预检，跨座位不能读取他席失败信息。"""
    if (seat, request_id) in failures:
        raise KnownInputFailureError()
    if any(request == request_id for _seat, request in failures):
        raise GameBoundaryError("请求标识不属于该座位")


def _check_input_terminal(
    state: GameState, connection: sqlite3.Connection, request_id: str
) -> None:
    cached = read_action_request(connection, state.created.game_id, request_id)
    has_action = any(_matches_action(event, request_id) for event in state.events)
    if cached is not None or has_action:
        raise GameBoundaryError("输入失败封套与业务动作/缓存矛盾，拒绝恢复")


def _matches_action(event: object, request_id: str) -> bool:
    return (
        isinstance(event, (ActionPlayed, ActionRejected))
        and event.payload.request_id == request_id
    )
