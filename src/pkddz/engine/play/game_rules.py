"""T-10 的纯动作校验与正式结算；不决定请求预检、预算或错误优先级。"""

from pkddz.core import (
    RANK_COUNT,
    CardId,
    CountVec,
    Move,
    ParseError,
    PatternKind,
    RulesConfig,
    Side,
    can_beat,
    card_id_to_rank,
    classify,
    official_scores,
    parse,
)
from pkddz.engine.events import GameFinishedPayload, Seat, WinnerSide, WireMove
from pkddz.engine.state import GameState


class IllegalActionError(ValueError):
    """玩家可归责的五类规则错误，code/message 均可用于冻结拒绝载荷。"""

    def __init__(self, code: str, message: str) -> None:
        """保存 05 §3.6 的原因码，不携带任何对手私有信息。"""
        super().__init__(message)
        self.code = code


def parse_action(text: str) -> CountVec:
    """解析玩家文本；只把 core.ParseError 归责为 PARSE_ERROR。"""
    try:
        return parse(text)
    except ParseError as error:
        raise IllegalActionError("PARSE_ERROR", "牌面无法解析") from error


def choose_cards(hand: tuple[int, ...], counts: CountVec) -> tuple[int, ...]:
    """从本座位手牌按具体 ID 升序选牌；缺牌抛 NOT_IN_HAND。

    只接收该座位手牌，绝不扫描对手手牌或将具体牌 ID 放进错误消息。
    """
    remaining = list(counts)
    selected = []
    for card in sorted(hand):
        rank = card_id_to_rank(CardId(card))
        if remaining[rank]:
            selected.append(card)
            remaining[rank] -= 1
    if any(remaining):
        raise IllegalActionError("NOT_IN_HAND", "手里没有这些牌")
    return tuple(selected)


def rules_for(state: GameState) -> RulesConfig:
    """将建局冻结规则快照映射到 core 配置，不使用全局默认替代本局规则。"""
    return RulesConfig(**state.created.payload.rules_config.model_dump())


def classify_action(counts: CountVec, rules: RulesConfig) -> Move:
    """按本局规则识别动作；无牌型时抛 INVALID_PATTERN。"""
    move = classify(counts, rules)
    if move is None:
        raise IllegalActionError("INVALID_PATTERN", "不是合法牌型")
    return move


def check_follow(move: Move, previous: Move | None) -> None:
    """验证首出 PASS 或压制关系；分别抛 MUST_PLAY/CANNOT_BEAT。"""
    if move.kind == PatternKind.PASS:
        if previous is None:
            raise IllegalActionError("MUST_PLAY", "首出不能 PASS")
        return
    if previous is not None and not can_beat(move, previous):
        raise IllegalActionError("CANNOT_BEAT", "压不过上家")


def wire_move(move: Move) -> WireMove:
    """将 core 规范动作映射为 05 的四字段 Move。"""
    return WireMove(
        kind=move.kind, main_rank=move.main_rank, length=move.length, text=move.text
    )


def hand_counts(hand: tuple[int, ...]) -> CountVec:
    """统计一个座位的具体牌点数，仅用于内部核心规则调用。"""
    counts = [0] * RANK_COUNT
    for card in hand:
        counts[card_id_to_rank(CardId(card))] += 1
    return tuple(counts)


def finished_payload(state: GameState) -> GameFinishedPayload:
    """对已出完的真实折叠状态结算正式分及 Q-006 统计；未结束抛 ValueError。"""
    if state.hands is None or all(state.hands):
        raise ValueError("尚无人出完，不能正常结算")
    winner: WinnerSide = "farmers"
    if not state.hands[Seat.LANDLORD]:
        winner = "landlord"
    plays = tuple(item for item in state.history if item.payload.card_ids)
    landlord_plays = sum(item.payload.seat == Seat.LANDLORD for item in plays)
    farmer_plays = len(plays) - landlord_plays
    return GameFinishedPayload(
        winner_side=winner,
        scores=official_scores(Side(winner), Seat.LANDLORD),
        bombs=_pattern_count(state, PatternKind.BOMB),
        rockets=_pattern_count(state, PatternKind.ROCKET),
        spring=winner == "landlord" and farmer_plays == 0,
        anti_spring=winner == "farmers" and landlord_plays == 1,
    )


def _pattern_count(state: GameState, kind: PatternKind) -> int:
    return sum(item.payload.move.kind == kind for item in state.history)
