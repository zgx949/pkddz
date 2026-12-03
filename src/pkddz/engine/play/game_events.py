"""T-10 事件草稿：真实 apply 验证每一步，整批交由 game_store 原子持久化。"""

from collections.abc import Mapping

from pydantic import JsonValue, TypeAdapter

from pkddz.core import Side, official_scores
from pkddz.engine.events import (
    ActionPlayed,
    ActionRejected,
    Event,
    Seat,
    ToolCalled,
    ToolCalledPayload,
)
from pkddz.engine.play.game_context import (
    ExecutionContext,
    FaultCause,
    GameBoundaryError,
    Presentation,
    SubmissionResult,
)
from pkddz.engine.play.game_rules import (
    check_follow,
    choose_cards,
    classify_action,
    finished_payload,
    parse_action,
    rules_for,
    wire_move,
)
from pkddz.engine.state import GameState, GameStatus, apply
from pkddz.store import JsonObject

_EVENT = TypeAdapter(Event)


class EventBatch:
    """局锁内的可变草稿；只更新本地前缀，SQL 成功之前不发布到 GameEngine。"""

    def __init__(self, state: GameState, context: ExecutionContext) -> None:
        """保存可信已折叠状态与调用边界时钟快照。"""
        self.state = state
        self.context = context
        self.events: list[Event] = []

    def add(self, kind: str, payload: dict[str, JsonValue]) -> None:
        """用冻结模型和真实 apply 校验事件，错误原样向上传播。"""
        event = _EVENT.validate_python(
            {
                "type": kind,
                "game_id": self.state.created.game_id,
                "seq": len(self.state.events),
                "ts": self.context.ts,
                "game_clock_ms": self.context.game_clock_ms,
                "payload": payload,
            }
        )
        self.state = apply(self.state, event)
        self.events.append(event)

    def start_turn(self) -> None:
        """从真实前缀生成下一回合；首回合为 1，其后递增。"""
        turn_id = 1
        if self.state.turn is not None:
            turn_id = self.state.turn.payload.turn_id + 1
        previous = None
        if self.state.last_move is not None:
            previous = self.state.last_move.model_dump(mode="json")
        self.add(
            "TurnStarted",
            {
                "turn_id": turn_id,
                "seat": int(self.state.next_seat),
                "lead": self.state.last_move is None,
                "prev_move": previous,
                "prev_seat": self.state.last_seat,
                "deadline_ms": self.context.deadline_ms,
                "budget": self.context.budget.model_dump(mode="json"),
            },
        )

    def tool(self, payload: ToolCalledPayload) -> None:
        """记录本次真实执行的工具事实；提交事实与动作/终局在同一批。"""
        self.add("ToolCalled", payload.model_dump(mode="json"))

    def finish(self) -> None:
        """最后一手后立即结算正式分；禁止在此期间另开回合或改判。"""
        self.add("GameFinished", finished_payload(self.state).model_dump(mode="json"))

    def forfeit(self, seat: Seat, cause: FaultCause | str) -> None:
        """按可信责任座位判阵营负，正式分复用 core，模型校验冻结 cause。"""
        winner = Side.LANDLORD
        if seat == Seat.LANDLORD:
            winner = Side.FARMERS
        self.add(
            "GameForfeited",
            {
                "fault_seat": int(seat),
                "fault_agent": self.state.created.payload.seat_map[str(seat)],
                "cause": cause,
                "winner_side": winner.value,
                "scores": list(official_scores(winner, Seat.LANDLORD)),
            },
        )


def require_turn(state: GameState) -> int:
    """取得可信当前开放回合；未准入状态抛内部领域异常。"""
    if state.turn is None or not state.turn_open:
        raise GameBoundaryError("没有有效的开放回合")
    return state.turn.payload.turn_id


_TAUNT_LIMIT = 30


_REASON_LIMIT = 40


_EMOTIONS = frozenset(
    ("neutral", "thinking", "smug", "shocked", "happy", "sad", "angry")
)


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


def _require_playing(state: GameState) -> None:
    if state.status != GameStatus.PLAYING:
        raise GameBoundaryError("工具执行需要 PLAYING 状态")
    require_turn(state)


def _validate_seat(seat: Seat) -> None:
    if not isinstance(seat, Seat):
        raise GameBoundaryError("seat 必须来自可信上下文中的 Seat")
