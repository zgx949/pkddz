"""T-10 单局提交协调：可信准入、一次纠正、阵营判罚及原子事实落盘。"""

import asyncio
import sqlite3
from collections.abc import Callable, Mapping

from pkddz.engine.budget import TurnBudget
from pkddz.engine.events import (
    ActionPlayed,
    ActionRejected,
    Seat,
    ToolCalled,
    ToolCalledPayload,
)
from pkddz.engine.game_context import (
    ExecutionContext,
    GameBoundaryError,
    Presentation,
    SubmissionResult,
    ToolCall,
)
from pkddz.engine.game_events import EventBatch, require_turn
from pkddz.engine.game_rules import (
    IllegalActionError,
    check_follow,
    choose_cards,
    classify_action,
    parse_action,
    rules_for,
    wire_move,
)
from pkddz.engine.game_store import load_state, persist
from pkddz.engine.state import GameState, GameStatus
from pkddz.store import ActionRequest, JsonObject, read_action_request, redact

_CORRECTIONS = 1
_REQUEST_LIMIT = 64
_EMPTY_PRESENTATION = Presentation()
_TAUNT_LIMIT = 30
_REASON_LIMIT = 40
_EMOTIONS = frozenset(
    ("neutral", "thinking", "smug", "shocked", "happy", "sad", "angry")
)


def _failure(code: str, message: str, attempts: int) -> SubmissionResult:
    return SubmissionResult(
        response={
            "ok": False,
            "reason_code": code,
            "message": message,
            "attempts_left": attempts,
        }
    )


def _owner(state: GameState, request_id: str) -> Seat | None:
    # 只信任持久化的引擎事件；旧缓存无唯一 owner 时 fail-closed。
    owners = set()
    for event in state.events:
        seat = _event_owner(event, request_id)
        if seat is not None:
            owners.add(seat)
    if len(owners) == 1:
        return owners.pop()
    return None


def _event_owner(event: object, request_id: str) -> Seat | None:
    if (
        isinstance(event, (ActionPlayed, ActionRejected))
        and event.payload.request_id == request_id
    ):
        return event.payload.seat
    if isinstance(event, ToolCalled) and event.payload.tool == "submit_action":
        args = event.payload.args
        if isinstance(args, Mapping) and args.get("request_id") == request_id:
            return event.payload.seat
    return None


def _attempts(state: GameState) -> int:
    turn_id = require_turn(state)
    failures = sum(
        isinstance(item, ActionRejected) and item.payload.turn_id == turn_id
        for item in state.events
    )
    return max(0, _CORRECTIONS + 1 - failures)


def _preflight(state: GameState, seat: Seat, turn_id: int) -> SubmissionResult | None:
    if state.status in (GameStatus.FINISHED, GameStatus.FORFEITED):
        return _failure("GAME_OVER", "本局已结束", 0)
    if state.status != GameStatus.PLAYING:
        raise GameBoundaryError("只有 PLAYING 可执行新调用，暂停仅允许幂等重放")
    current_turn = require_turn(state)
    if turn_id != current_turn:
        return _failure("STALE_TURN", "不是当前回合", _attempts(state))
    if seat != state.next_seat:
        return _failure("NOT_YOUR_TURN", "不是你的回合", 0)
    return None


def _validate_seat(seat: Seat) -> None:
    if not isinstance(seat, Seat):
        raise GameBoundaryError("seat 必须来自可信上下文中的 Seat")


class GameEngine:
    """单局事务协调；state 是全知缓存，玩家数据只走 observation 出口。"""

    def __init__(
        self,
        connection: sqlite3.Connection,
        game_id: str,
        snapshot: Callable[[GameState], ExecutionContext],
    ) -> None:
        """绑定已有局、真实存储连接与可信快照回调；坏事实直接抛异常。"""
        self._connection = connection
        self._game_id = game_id
        self._snapshot = snapshot
        self._lock = asyncio.Lock()
        self._tools_owner: object | None = None
        self.state = load_state(connection, game_id)

    @property
    def game_id(self) -> str:
        """返回引擎固定局身份，供可信工具边界核验。"""
        return self._game_id

    @property
    def connection(self) -> sqlite3.Connection:
        """返回固定真实连接对象；事件内容相同不能替代连接身份。"""
        return self._connection

    def claim_runtime(self, owner: object) -> None:
        """Q022：每个引擎实例只允许一个工具运行时，同 owner 重复声明幂等。"""
        if owner is None:
            raise GameBoundaryError("工具运行时 owner 不得为空")
        if self._tools_owner is not None and self._tools_owner is not owner:
            raise GameBoundaryError("引擎已经绑定另一工具运行时")
        self._tools_owner = owner

    def context_account(self, state: GameState | None = None) -> TurnBudget | None:
        """Q022：仅开放回合读取只读账户见证，不触发关闭态快照建新账户。"""
        target = state
        if target is None:
            target = self.state
        if target.turn is None or not target.turn_open:
            return None
        account = self._snapshot(target).account
        if account is not None and not isinstance(account, TurnBudget):
            raise GameBoundaryError("可信账户见证必须是 TurnBudget")
        return account

    async def start(self) -> GameState:
        """从 DEALT 开始首回合；已有开放回合则返回真实恢复状态。"""
        async with self._lock:
            self.state = load_state(self._connection, self._game_id)
            if self.state.status == GameStatus.PLAYING and self.state.turn_open:
                return self.state
            if self.state.status != GameStatus.DEALT:
                raise GameBoundaryError("start 需要已发牌的 DEALT 状态")
            batch = EventBatch(self.state, self._snapshot(self.state))
            batch.start_turn()
            self.state = persist(self._connection, self.state, batch.events)
            return self.state

    async def submit(
        self,
        seat: Seat,
        turn_id: int,
        request_id: str,
        text: str,
        *,
        presentation: Presentation = _EMPTY_PRESENTATION,
    ) -> SubmissionResult:
        """按可信座位提交；原 owner 重放优先于过期/终局/暂停，预检不落事件。"""
        _validate_seat(seat)
        if not isinstance(request_id, str) or len(request_id) > _REQUEST_LIMIT:
            raise GameBoundaryError("工具边界必须验证 request_id 为至多 64 字符")
        async with self._lock:
            self.state = load_state(self._connection, self._game_id)
            previous = self._replay(seat, request_id)
            if previous is not None:
                return previous
            rejected = _preflight(self.state, seat, turn_id)
            if rejected is not None:
                return rejected
            return self._execute(seat, request_id, text, presentation)

    def _replay(self, seat: Seat, request_id: str) -> SubmissionResult | None:
        response = read_action_request(self._connection, self._game_id, request_id)
        if response is None:
            return None
        if _owner(self.state, request_id) != seat:
            return _failure("NOT_YOUR_TURN", "请求不属于该座位", 0)
        return SubmissionResult(response=response, duplicate=True)

    def _execute(
        self, seat: Seat, request_id: str, text: str, presentation: Presentation
    ) -> SubmissionResult:
        batch = EventBatch(self.state, self._snapshot(self.state))
        payload: JsonObject = {
            "turn_id": require_turn(self.state),
            "seat": int(seat),
            "request_id": request_id,
        }
        response = self._outcome(batch, payload, text, presentation)
        request = ActionRequest(request_id=request_id, response=response)
        self.state = persist(
            self._connection, self.state, batch.events, request=request
        )
        return SubmissionResult(response=response)

    def _outcome(
        self,
        batch: EventBatch,
        payload: JsonObject,
        text: str,
        presentation: Presentation,
    ) -> JsonObject:
        if batch.context.fault is not None:
            _submission_tool(batch, payload, text, presentation, ok=False)
            return _budget_forfeit(batch)
        try:
            accepted = _validated_play(batch.state, payload, text, presentation)
        except IllegalActionError as error:
            _submission_tool(batch, payload, text, presentation, ok=False)
            return self._reject(batch, payload, text, error)
        _submission_tool(batch, payload, text, presentation, ok=True)
        batch.add("ActionPlayed", accepted)
        game_over = batch.state.hands is not None and not all(batch.state.hands)
        if game_over:
            batch.finish()
        else:
            batch.context = self._snapshot(batch.state)
            batch.start_turn()
        return {"ok": True, "move": accepted["move"], "game_over": game_over}

    def _reject(
        self,
        batch: EventBatch,
        payload: JsonObject,
        text: str,
        error: IllegalActionError,
    ) -> JsonObject:
        attempts = max(0, _attempts(batch.state) - 1)
        response = _failure(error.code, str(error), attempts).response
        batch.add(
            "ActionRejected",
            {
                **payload,
                "raw": text,
                "reason_code": error.code,
                "message": str(error),
                "attempts_left": attempts,
            },
        )
        if attempts == 0:
            batch.forfeit(batch.state.next_seat, "illegal_twice")
        return response

    async def record_input_failure(self, call: ToolCall) -> GameState:
        """Q022/R1：写引擎权威输入失败封套，不记动作/缓存或扣规则非法机会。"""
        _validate_seat(call.seat)
        if call.tool != "submit_action" or call.ok is not False:
            raise GameBoundaryError("仅接受失败的提交参数调用事实")
        async with self._lock:
            self.state = load_state(self._connection, self._game_id)
            _require_playing(self.state)
            if call.seat != self.state.next_seat:
                raise GameBoundaryError("提交参数失败只允许当前本人")
            batch = EventBatch(self.state, self._snapshot(self.state))
            batch.tool(
                ToolCalledPayload(
                    turn_id=require_turn(self.state),
                    seat=call.seat,
                    tool=call.tool,
                    args={
                        "failure_kind": "input_validation",
                        "request_id": _input_request_id(call),
                        "input": call.args,
                    },
                    ok=False,
                    ms=call.ms,
                )
            )
            if batch.context.fault is not None:
                batch.forfeit(self.state.next_seat, batch.context.fault)
            self.state = persist(self._connection, self.state, batch.events)
            return self.state

    async def tool_called(self, call: ToolCall) -> GameState:
        """记录查询及预算判罚；提交事实只走 submit/record_input_failure。"""
        _validate_seat(call.seat)
        if call.tool == "submit_action":
            raise GameBoundaryError("提交事件必须由 submit 原子记录")
        async with self._lock:
            self.state = load_state(self._connection, self._game_id)
            _require_playing(self.state)
            batch = EventBatch(self.state, self._snapshot(self.state))
            if batch.context.fault is not None and call.seat != self.state.next_seat:
                raise GameBoundaryError("非本回合查询不能判罚当前回合")
            batch.tool(
                ToolCalledPayload(
                    turn_id=require_turn(self.state),
                    seat=call.seat,
                    tool=call.tool,
                    args=call.args,
                    ok=call.ok,
                    ms=call.ms,
                )
            )
            if batch.context.fault is not None:
                batch.forfeit(self.state.next_seat, batch.context.fault)
            self.state = persist(self._connection, self.state, batch.events)
            return self.state


def _input_request_id(call: ToolCall) -> str | None:
    if not isinstance(call.args, Mapping):
        return None
    value = call.args.get("request_id")
    if not isinstance(value, str) or not value:
        return None
    if len(value) > _REQUEST_LIMIT or redact(value) != value:
        return None
    return value


def _require_playing(state: GameState) -> None:
    if state.status != GameStatus.PLAYING:
        raise GameBoundaryError("工具执行需要 PLAYING 状态")
    require_turn(state)


def _validated_play(
    state: GameState, payload: JsonObject, text: str, presentation: Presentation
) -> JsonObject:
    if state.hands is None:
        raise GameBoundaryError("提交需要已发牌")
    counts = parse_action(text)
    chosen = choose_cards(state.hands[state.next_seat], counts)
    rules = rules_for(state)
    move = classify_action(counts, rules)
    previous = None
    if state.last_move is not None:
        previous = classify_action(parse_action(state.last_move.text), rules)
    check_follow(move, previous)
    return {
        **payload,
        "move": wire_move(move).model_dump(mode="json"),
        "card_ids": list(chosen),
        **_presentation(presentation),
    }


def _presentation(presentation: Presentation) -> JsonObject:
    taunt = None
    reason = None
    if presentation.taunt is not None:
        taunt = presentation.taunt[:_TAUNT_LIMIT]
    if presentation.reason is not None:
        reason = presentation.reason[:_REASON_LIMIT]
    if presentation.emotion is not None and presentation.emotion not in _EMOTIONS:
        raise GameBoundaryError("emotion 必须由工具 Schema 验证")
    return {"taunt": taunt, "emotion": presentation.emotion, "reason": reason}


def _submission_tool(
    batch: EventBatch,
    payload: JsonObject,
    text: str,
    presentation: Presentation,
    *,
    ok: bool,
) -> None:
    args = {**payload, "cards": text, **_presentation(presentation)}
    args.pop("seat")  # 05 工具没有 seat 参数；身份只在可信事件信封中。
    batch.tool(
        ToolCalledPayload.model_validate(
            {
                "turn_id": require_turn(batch.state),
                "seat": batch.state.next_seat,
                "tool": "submit_action",
                "args": args,
                "ok": ok,
                "ms": 0,
            }
        )
    )


def _budget_forfeit(batch: EventBatch) -> JsonObject:
    cause = batch.context.fault
    if cause is None:
        raise GameBoundaryError("预算判罚需要可信 fault")
    batch.forfeit(batch.state.next_seat, cause)
    return _failure("BUDGET_EXHAUSTED", "调用边界已确认预算或提交期限耗尽", 0).response
