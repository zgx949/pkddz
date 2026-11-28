"""T-10 事件草稿：真实 apply 验证每一步，整批交由 game_store 原子持久化。"""

from pydantic import JsonValue, TypeAdapter

from pkddz.core import Side, official_scores
from pkddz.engine.events import Event, Seat, ToolCalledPayload
from pkddz.engine.game_context import ExecutionContext, FaultCause, GameBoundaryError
from pkddz.engine.game_rules import finished_payload
from pkddz.engine.state import GameState, apply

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
