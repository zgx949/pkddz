"""从 T07 已验证状态提取演出内部快照，不调用玩家信息出口。"""

from pydantic import JsonValue

from pkddz.core import RANK_SYMBOLS, CardId, card_id_to_rank
from pkddz.engine import GameState
from pkddz.show.compile._models import OverlaySnapshot


def snapshot(state: GameState) -> OverlaySnapshot:
    """提取全知演出值；不包括 seed、reason、配置或其他玩家上下文。"""
    hands: tuple[str, ...] = ("", "", "")
    counts: tuple[int, ...] = (0, 0, 0)
    if state.hands is not None:
        hands = tuple(_hand_text(hand) for hand in state.hands)
        counts = tuple(map(len, state.hands))
    last_move = None
    if state.last_move is not None and state.last_seat is not None:
        move = state.last_move
        last_move = (state.last_seat, move)
    turn_id = None
    seat = None
    if state.turn is not None and state.turn_open:
        turn_id = state.turn.payload.turn_id
        seat = int(state.turn.payload.seat)
    scores = (0, 0, 0)
    if state.result is not None:
        scores = state.result.payload.scores
    return OverlaySnapshot(
        hands, counts, last_move, scores, turn_id, seat, state.status.value
    )


def snapshot_payload(value: OverlaySnapshot) -> dict[str, JsonValue]:
    """严格输出 Q017 的八字段，不暴露具体牌 ID、种子或演出历史。"""
    last_move: JsonValue = None
    if value.last_move is not None:
        seat, move = value.last_move
        last_move = {"seat": int(seat), "move": move.model_dump(mode="json")}
    return {
        "status": value.status,
        "landlord_seat": 0,
        "turn_id": value.turn_id,
        "seat": value.seat,
        "hands": _seat_values(value.hands),
        "cards_left": _seat_values(value.cards_left),
        "last_move": last_move,
        "scores": list(value.scores),
    }


def _seat_values(values: tuple[str | int, ...]) -> dict[str, JsonValue]:
    return {str(index): value for index, value in enumerate(values)}


def _hand_text(cards: tuple[int, ...]) -> str:
    ranks = sorted(card_id_to_rank(CardId(card)) for card in cards)
    return "".join(RANK_SYMBOLS[rank] for rank in ranks)
