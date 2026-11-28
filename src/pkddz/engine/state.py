"""engine 层的纯状态折叠：验证事件顺序、回合转换及 NFR-02 牌守恒。"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from itertools import chain

from pkddz.core import (
    DECK_SIZE,
    RANK_COUNT,
    CardId,
    Move,
    PatternKind,
    RulesConfig,
    can_beat,
    card_id_to_rank,
    classify,
    parse,
)
from pkddz.engine.events import (
    ActionPlayed,
    ActionRejected,
    Dealt,
    Event,
    GameCreated,
    GameFinished,
    GameForfeited,
    Seat,
    ToolCalled,
    TurnResumed,
    TurnStarted,
    TurnSuspended,
    WireMove,
)

_SEAT_COUNT = 3
_HAND_SIZES = (20, 17, 17)
_PASSES_TO_RESET = 2
type Hands = tuple[tuple[int, ...], tuple[int, ...], tuple[int, ...]]


class FoldError(ValueError):
    """事件流顺序、状态转换、动作或具体牌守恒不成立时抛出。"""


class GameStatus(StrEnum):
    """FR-ENG-01 的内部状态，不作为玩家视图。"""

    CREATED = "CREATED"
    DEALT = "DEALT"
    PLAYING = "PLAYING"
    SUSPENDED = "SUSPENDED"
    FINISHED = "FINISHED"
    FORFEITED = "FORFEITED"


@dataclass(frozen=True)
class GameState:
    """仅供 engine 使用的不可变快照；保留事实但不执行预算或计分。

    created 保存规则和选手信息；events 是已应用的不可变事件前缀。
    hands 在 Dealt 前为 None，bottom 为展示信息，不再次计入牌堆。
    last_move / last_seat 表示当前待压制动作；连续两次 PASS 将二者清空。
    turn_open 区分尚待动作的回合和等待下一个 TurnStarted 的事件前缀。
    result 原样保存终局事件；history 包含所有座位的 PASS。
    """

    created: GameCreated
    events: tuple[Event, ...] = ()
    status: GameStatus = GameStatus.CREATED
    hands: Hands | None = None
    bottom: tuple[int, ...] = ()
    played: tuple[int, ...] = ()
    history: tuple[ActionPlayed, ...] = ()
    last_move: WireMove | None = None
    last_seat: Seat | None = None
    passes: int = 0
    next_seat: Seat = Seat.LANDLORD
    turn: TurnStarted | None = None
    turn_open: bool = False
    result: GameFinished | GameForfeited | None = None


def fold(events: Sequence[Event]) -> GameState:
    """按 apply 归约一个局的完整事件前缀，不修改输入。

    Args:
        events: 从 seq=0 的 GameCreated 开始、无断号的同局事件序列。

    Returns:
        该前缀唯一确定的不可变状态。

    Raises:
        FoldError: 空流或任一事件无法应用；不返回虚构的未建局状态。
    """
    state = None
    for event in events:
        state = apply(state, event)
    if state is None:
        raise FoldError("空事件流没有 GameState")
    return state


def apply(state: GameState | None, event: Event) -> GameState:
    """应用一个事实，返回新快照；None 仅可用于初始 GameCreated。

    Args:
        state: 已折叠前缀的状态，或首次应用时的 None。
        event: 05 §2 的一个类型化事件，不读取时钟或外部状态。

    Returns:
        经过顺序、转换和守恒校验的新状态。

    Raises:
        FoldError: 非法顺序、跨局事件、非法转换或具体牌不守恒。
    """
    if state is None:
        if not isinstance(event, GameCreated) or event.seq != 0:
            raise FoldError("首事件必须是 seq=0 的 GameCreated")
        return GameState(created=event, events=(event,))
    _validate_header(state, event)
    updated = _transition(state, event)
    _check_conservation(updated)
    return replace(updated, events=(*state.events, event))


def _validate_header(state: GameState, event: Event) -> None:
    if event.game_id != state.created.game_id:
        raise FoldError("事件 game_id 不一致")
    if event.seq != state.events[-1].seq + 1:
        raise FoldError("事件 seq 断号、重复或乱序")
    if state.status in (GameStatus.FINISHED, GameStatus.FORFEITED):
        raise FoldError("终局后不能追加事件")
    # FR-RULE-09：最后一手已定胜负，只允许补记正常终局的分数和统计。
    if _winner(state) is not None and not isinstance(event, GameFinished):
        raise FoldError("已有选手出完牌，只能追加 GameFinished")


def _transition(state: GameState, event: Event) -> GameState:
    handlers = {
        Dealt: _deal,
        TurnStarted: _start_turn,
        ActionPlayed: _play,
        ToolCalled: _tool_called,
        ActionRejected: _reject,
        TurnSuspended: _suspend,
        TurnResumed: _resume,
        GameFinished: _finish,
        GameForfeited: _forfeit,
    }
    # 类型由十种冻结事件分派；GameCreated 只能出现在空状态。
    handler = handlers.get(type(event))
    if handler is None:
        raise FoldError("重复 GameCreated 或未知事件")
    return handler(state, event)


def _deal(state: GameState, event: Event) -> GameState:
    if not isinstance(event, Dealt) or state.status != GameStatus.CREATED:
        raise FoldError("Dealt 只能发生于 CREATED")
    payload = event.payload
    if tuple(map(len, payload.hands)) != _HAND_SIZES:
        raise FoldError("发牌必须是地主 20 张、农民各 17 张")
    if len(set(payload.bottom)) != len(payload.bottom):
        raise FoldError("底牌不能重复")
    if not set(payload.bottom) <= set(payload.hands[Seat.LANDLORD]):
        raise FoldError("底牌必须已经包含于地主手牌")
    return replace(
        state, status=GameStatus.DEALT, hands=payload.hands, bottom=payload.bottom
    )


def _start_turn(state: GameState, event: Event) -> GameState:
    if not isinstance(event, TurnStarted):
        raise FoldError("需要 TurnStarted")
    if state.status not in (GameStatus.DEALT, GameStatus.PLAYING) or state.turn_open:
        raise FoldError("尚未发牌、暂停或当前回合未完成")
    payload = event.payload
    if state.hands is None or any(not hand for hand in state.hands):
        raise FoldError("已有选手出完牌，必须结束")
    if state.turn is not None and payload.turn_id <= state.turn.payload.turn_id:
        raise FoldError("turn_id 必须单调递增")
    if payload.seat != state.next_seat or payload.lead != (state.last_move is None):
        raise FoldError("回合座位或首出标志不符")
    if payload.prev_move != state.last_move or payload.prev_seat != state.last_seat:
        raise FoldError("上手牌或上手座位与已折叠状态不符")
    return replace(state, status=GameStatus.PLAYING, turn=event, turn_open=True)


def _turn(state: GameState, turn_id: int) -> TurnStarted:
    if state.turn is None or not state.turn_open:
        raise FoldError("没有待完成的回合")
    if turn_id != state.turn.payload.turn_id:
        raise FoldError("事件 turn_id 与当前回合不符")
    return state.turn


def _playing_turn(state: GameState, turn_id: int, seat: Seat) -> None:
    if state.status != GameStatus.PLAYING:
        raise FoldError("动作只能发生于 PLAYING")
    turn = _turn(state, turn_id)
    if turn.payload.seat != seat:
        raise FoldError("动作座位与当前回合不符")


def _rules(state: GameState) -> RulesConfig:
    config = state.created.payload.rules_config
    return RulesConfig(
        version=config.version,
        kicker_same_rank_as_main=config.kicker_same_rank_as_main,
        plane_wings_allow_bomb_cards=config.plane_wings_allow_bomb_cards,
        allow_four_with_two=config.allow_four_with_two,
        allow_rocket_as_pair_kicker=config.allow_rocket_as_pair_kicker,
    )


def _move(state: GameState, wire: WireMove) -> Move:
    try:
        move = classify(parse(wire.text), _rules(state))
    except ValueError as error:
        raise FoldError("Move.text 无法解析") from error
    if move is None:
        raise FoldError("Move.text 不是本局规则下的合法牌型")
    expected = (move.kind, move.main_rank, move.length, move.text)
    if (wire.kind, wire.main_rank, wire.length, wire.text) != expected:
        raise FoldError("wire Move 与 classify 的规范结果不一致")
    return move


def _counts(card_ids: tuple[int, ...]) -> tuple[int, ...]:
    counts = [0] * RANK_COUNT
    for card_id in card_ids:
        counts[card_id_to_rank(CardId(card_id))] += 1
    return tuple(counts)


def _play(state: GameState, event: Event) -> GameState:
    if not isinstance(event, ActionPlayed):
        raise FoldError("需要 ActionPlayed")
    payload = event.payload
    _playing_turn(state, payload.turn_id, payload.seat)
    move = _move(state, payload.move)
    if move.cards != _counts(payload.card_ids):
        raise FoldError("card_ids 的点数与 Move 不符")
    if move.kind == PatternKind.PASS:
        updated = _pass(state)
    else:
        updated = _play_cards(state, event, move)
    return replace(updated, history=(*state.history, event), turn_open=False)


def _pass(state: GameState) -> GameState:
    if state.last_move is None or state.last_seat is None:
        raise FoldError("首出不能 PASS")
    passes = state.passes + 1
    next_seat = Seat((state.next_seat + 1) % _SEAT_COUNT)
    if passes == _PASSES_TO_RESET:
        return replace(
            state, passes=0, last_move=None, last_seat=None, next_seat=state.last_seat
        )
    return replace(state, passes=passes, next_seat=next_seat)


def _play_cards(state: GameState, event: ActionPlayed, move: Move) -> GameState:
    payload = event.payload
    if state.hands is None:
        raise FoldError("尚未发牌")
    hand = state.hands[payload.seat]
    chosen = frozenset(payload.card_ids)
    if len(chosen) != len(payload.card_ids) or not chosen <= set(hand):
        raise FoldError("card_ids 重复或不属于该座位手牌")
    if state.last_move is not None and not can_beat(
        move, _move(state, state.last_move)
    ):
        raise FoldError("动作压不过上一手")
    hands = list(state.hands)
    hands[payload.seat] = tuple(card for card in hand if card not in chosen)
    return replace(
        state,
        hands=(hands[0], hands[1], hands[2]),
        played=(*state.played, *payload.card_ids),
        last_move=payload.move,
        last_seat=payload.seat,
        passes=0,
        next_seat=Seat((payload.seat + 1) % _SEAT_COUNT),
    )


def _tool_called(state: GameState, event: Event) -> GameState:
    if not isinstance(event, ToolCalled) or state.status != GameStatus.PLAYING:
        raise FoldError("工具调用只能发生于 PLAYING")
    _turn(state, event.payload.turn_id)
    # 非本回合座位也可查询（05 §3.2）；预算规则由 T-11 处理。
    return state


def _reject(state: GameState, event: Event) -> GameState:
    if not isinstance(event, ActionRejected):
        raise FoldError("需要 ActionRejected")
    _playing_turn(state, event.payload.turn_id, event.payload.seat)
    return state


def _suspend(state: GameState, event: Event) -> GameState:
    if not isinstance(event, TurnSuspended) or state.status != GameStatus.PLAYING:
        raise FoldError("只能暂停 PLAYING 的回合")
    _turn(state, event.payload.turn_id)
    return replace(state, status=GameStatus.SUSPENDED)


def _resume(state: GameState, event: Event) -> GameState:
    if not isinstance(event, TurnResumed) or state.status != GameStatus.SUSPENDED:
        raise FoldError("只能恢复 SUSPENDED 的回合")
    _turn(state, event.payload.turn_id)
    return replace(state, status=GameStatus.PLAYING)


def _winner(state: GameState) -> str | None:
    if state.hands is None:
        return None
    if not state.hands[Seat.LANDLORD]:
        return "landlord"
    if any(not hand for hand in state.hands[1:]):
        return "farmers"
    return None


def _finish(state: GameState, event: Event) -> GameState:
    if not isinstance(event, GameFinished) or state.status != GameStatus.PLAYING:
        raise FoldError("GameFinished 只能发生于 PLAYING")
    if event.payload.winner_side != _winner(state):
        raise FoldError("GameFinished 与出完手牌的阵营不符")
    return replace(state, status=GameStatus.FINISHED, result=event, turn_open=False)


def _forfeit(state: GameState, event: Event) -> GameState:
    if not isinstance(event, GameForfeited) or state.status != GameStatus.PLAYING:
        raise FoldError("GameForfeited 只能发生于 PLAYING")
    payload = event.payload
    if payload.fault_agent != state.created.payload.seat_map[str(payload.fault_seat)]:
        raise FoldError("fault_agent 与座位映射不符")
    winner = "landlord"
    if payload.fault_seat == Seat.LANDLORD:
        winner = "farmers"
    if payload.winner_side != winner:
        raise FoldError("判负结果的胜方与故障阵营不符")
    return replace(state, status=GameStatus.FORFEITED, result=event, turn_open=False)


def _check_conservation(state: GameState) -> None:
    if state.hands is None:
        return
    # NFR-02：bottom 是地主手牌的展示子集，不能在这里重复计数。
    cards = (*chain.from_iterable(state.hands), *state.played)
    if len(cards) != DECK_SIZE or set(cards) != set(range(DECK_SIZE)):
        raise FoldError("三家手牌加已出牌必须是完整且无重复的 54 张牌")
