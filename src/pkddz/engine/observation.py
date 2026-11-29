"""engine 层的玩家信息隔离出口与独立裁判投影；不做 IO 或预算计算。"""

from collections.abc import Mapping
from copy import deepcopy
from typing import Literal, TypedDict

from pydantic import JsonValue

from pkddz.core import RANK_SYMBOLS, CardId, card_id_to_rank
from pkddz.engine.events import ActionPlayed, Budget, Seat
from pkddz.engine.state import GameState, GameStatus


class ObservationError(ValueError):
    """座位不合法或状态尚不足以构造完整观测时抛出。"""


# 投影返回独立可变 wire 容器以便直接 JSON 序列化；不共享内部状态的容器。
class _BudgetView(TypedDict):
    time_left_ms: int
    queries_left: int
    submits_left: int


class _PublicMove(TypedDict):
    seat: int
    kind: str
    text: str


class _HistoryEntry(_PublicMove):
    turn_id: int


class _Observation(TypedDict):
    game_id: str
    turn_id: int
    my_seat: int
    my_role: Literal["landlord", "farmer"]
    landlord_seat: int
    teammate_seat: int | None
    my_hand: str
    bottom_cards: str
    cards_left: dict[str, int]
    is_my_turn: bool
    must_lead: bool
    last_move: _PublicMove | None
    history: list[_HistoryEntry]
    budget: _BudgetView


class _RefereeView(TypedDict):
    game_id: str
    status: str
    turn_id: int | None
    landlord_seat: int
    hands: dict[str, list[int]] | None
    bottom_cards: list[int]
    history: list[dict[str, JsonValue]]
    budget: _BudgetView | None
    agents: dict[str, JsonValue]
    seat_map: dict[str, str]
    result: dict[str, JsonValue] | None


def build_observation(state: GameState, seat: Seat, *, budget: Budget) -> _Observation:
    """按 05 §3.2 的白名单生成一个座位的完整玩家观测。

    Args:
        state: 已由 fold/apply 校验的内部状态，绝不直接序列化给玩家。
        seat: 可信调用边界从凭证确定的座位，不是玩家工具参数。
        budget: 调用方/T-11 已计算的剩余快照；本函数不读时钟、不扣预算。

    Returns:
        仅含自己的手牌及公开信息的独立 JSON 容器，历史包含所有 PASS。

    Raises:
        ObservationError: 非 Seat 座位，或 CREATED/DEALT 尚无可用回合。
    """
    if not isinstance(seat, Seat):
        raise ObservationError("seat 必须是可信上下文中的 Seat")
    if state.hands is None or state.turn is None:
        raise ObservationError("完整玩家观测需要已发牌并开始回合")
    is_my_turn = (
        state.status == GameStatus.PLAYING
        and state.turn_open
        and state.turn.payload.seat == seat
    )
    # FR-AGT-05/NFR-03：只逐字段投影；不 dump GameState 或原始事件。
    return {
        "game_id": state.created.game_id,
        "turn_id": state.turn.payload.turn_id,
        "my_seat": int(seat),
        "my_role": _role(seat),
        "landlord_seat": int(Seat.LANDLORD),
        "teammate_seat": _teammate(seat),
        "my_hand": _hand_text(state.hands[seat]),
        "bottom_cards": _hand_text(state.bottom),
        "cards_left": _cards_left(state),
        "is_my_turn": is_my_turn,
        "must_lead": is_my_turn and state.last_move is None,
        "last_move": _last_move(state),
        "history": [_history_entry(event) for event in state.history],
        "budget": _budget_view(budget),
    }


def build_referee_view(
    state: GameState,
    *,
    budget: Budget | None,
    agents: Mapping[str, JsonValue],
    allow_unknown_budget: bool = False,
) -> _RefereeView:
    """生成仅供独立裁判边界使用的全知视图，不调用玩家投影。

    Args:
        state: 已校验的内部状态，CREATED/DEALT 也可查看。
        budget: 调用方计算的剩余快照；尚无回合时可为 None。
        agents: 可信内部上下文提供的选手配置，复制后只用于裁判视图。
        allow_unknown_budget: 显式允许只读未附着局返回未知余额 null（Q-027）。

    Returns:
        含三家具体牌、底牌、完整动作历史、预算、配置和已有结果的 JSON 容器。

    Raises:
        ObservationError: 已有回合却未提供真实剩余预算。
    """
    if state.turn is not None and budget is None and not allow_unknown_budget:
        raise ObservationError("已有回合的裁判视图需要剩余预算快照")
    turn_id = None
    if state.turn is not None:
        turn_id = state.turn.payload.turn_id
    result = None
    if state.result is not None:
        result = state.result.model_dump(mode="json")
    remaining = None
    if budget is not None:
        remaining = _budget_view(budget)
    return {
        "game_id": state.created.game_id,
        "status": state.status.value,
        "turn_id": turn_id,
        "landlord_seat": int(Seat.LANDLORD),
        "hands": _referee_hands(state),
        "bottom_cards": list(state.bottom),
        "history": [event.model_dump(mode="json") for event in state.history],
        "budget": remaining,
        "agents": deepcopy(dict(agents)),
        "seat_map": dict(state.created.payload.seat_map),
        "result": result,
    }


def _role(seat: Seat) -> Literal["landlord", "farmer"]:
    if seat == Seat.LANDLORD:
        return "landlord"
    return "farmer"


def _teammate(seat: Seat) -> int | None:
    teammates = {Seat.LANDLORD: None, Seat.FARMER_ONE: 2, Seat.FARMER_TWO: 1}
    return teammates[seat]


def _hand_text(cards: tuple[int, ...]) -> str:
    ranks = sorted(card_id_to_rank(CardId(card)) for card in cards)
    # 空手是空文本；core.to_text 的空向量 PASS 是动作，不能作为手牌。
    return "".join(RANK_SYMBOLS[rank] for rank in ranks)


def _cards_left(state: GameState) -> dict[str, int]:
    if state.hands is None:
        raise ObservationError("尚未发牌")
    return {str(seat): len(hand) for seat, hand in enumerate(state.hands)}


def _last_move(state: GameState) -> _PublicMove | None:
    if state.last_move is None or state.last_seat is None:
        return None
    return {
        "seat": int(state.last_seat),
        "kind": state.last_move.kind.value,
        "text": state.last_move.text,
    }


def _history_entry(event: ActionPlayed) -> _HistoryEntry:
    # FR-AGT-06：演出台词/表情/理由和 request_id/card_ids 都不进入玩家历史。
    return {
        "turn_id": event.payload.turn_id,
        "seat": int(event.payload.seat),
        "text": event.payload.move.text,
        "kind": event.payload.move.kind.value,
    }


def _budget_view(budget: Budget) -> _BudgetView:
    return {
        "time_left_ms": budget.time_left_ms,
        "queries_left": budget.queries_left,
        "submits_left": budget.submits_left,
    }


def _referee_hands(state: GameState) -> dict[str, list[int]] | None:
    if state.hands is None:
        return None
    return {str(seat): list(hand) for seat, hand in enumerate(state.hands)}
