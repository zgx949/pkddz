"""从 T07 已验证状态提取演出内部快照，不调用玩家信息出口。"""

from pkddz.core import RANK_SYMBOLS, CardId, card_id_to_rank
from pkddz.engine import GameState
from pkddz.show._models import OverlaySnapshot


def snapshot(state: GameState) -> OverlaySnapshot:
    """提取全知演出值；不包括 seed、reason、配置或其他玩家上下文。"""
    hands: tuple[str, ...] = ()
    counts: tuple[int, ...] = ()
    if state.hands is not None:
        hands = tuple(_hand_text(hand) for hand in state.hands)
        counts = tuple(map(len, state.hands))
    last_move = None
    if state.last_move is not None and state.last_seat is not None:
        move = state.last_move
        last_move = (int(state.last_seat), move.kind.value, move.text)
    turn_id = None
    seat = None
    if state.turn is not None:
        turn_id = state.turn.payload.turn_id
        seat = int(state.turn.payload.seat)
    scores = (0, 0, 0)
    if state.result is not None:
        scores = state.result.payload.scores
    return OverlaySnapshot(
        hands, counts, last_move, scores, turn_id, seat, state.status.value
    )


def _hand_text(cards: tuple[int, ...]) -> str:
    ranks = sorted(card_id_to_rank(CardId(card)) for card in cards)
    return "".join(RANK_SYMBOLS[rank] for rank in ranks)
