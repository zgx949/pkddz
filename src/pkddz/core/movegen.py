"""core 层的合法动作生成：按牌型结构枚举、规范分类并固定排序。"""

from collections.abc import Iterable, Iterator
from itertools import chain, combinations, repeat

from pkddz.core.cards import EMPTY_COUNTS, CountVec, Rank, to_text
from pkddz.core.compare import can_beat
from pkddz.core.patterns import Move, PatternKind, classify
from pkddz.core.rules_config import RulesConfig

_PAIR_SIZE = 2
_TRIPLE_SIZE = 3
_BOMB_SIZE = 4
_MIN_STRAIGHT = 5
_MIN_PAIR_STRAIGHT = 3
_MIN_PLANE = 2


def legal_moves(hand: CountVec, prev: Move | None, cfg: RulesConfig) -> list[Move]:
    """返回手牌中全部合法动作，执行 FR-RULE-04/05。

    Args:
        hand: 满足 T-01 物理张数约束的手牌计数向量。
        prev: 应手时待压制的合法非 PASS 动作；首出时为 None。
        cfg: FR-RULE-03 的规则配置。

    Returns:
        按枚举声明顺序、主点数和带牌点数升序排列的规范 Move。
        应手时 PASS 在第一位，首出不含 PASS；同一计数向量只出现一次。
        同主点且带牌相同时以长度升序打破平局，保证结果完全确定。

    Raises:
        ValueError: hand 不满足 T-01 的计数向量约束。
    """
    to_text(hand)
    moves = []
    # Q-004：先按向量去重，再交给 classify 选择唯一解释；不沿用生成时的分解。
    for cards in set(_candidates(hand, cfg)):
        move = classify(cards, cfg)
        if move is not None and (prev is None or can_beat(move, prev)):
            moves.append(move)
    if prev is not None:
        moves.append(Move(PatternKind.PASS, -1, 1, EMPTY_COUNTS))
    return sorted(moves, key=_sort_key)


def _candidates(hand: CountVec, cfg: RulesConfig) -> Iterator[CountVec]:
    yield from _same_rank_vectors(hand)
    yield from _runs(hand, 1, _MIN_STRAIGHT)
    yield from _runs(hand, _PAIR_SIZE, _MIN_PAIR_STRAIGHT)
    yield from _runs(hand, _TRIPLE_SIZE, _MIN_PLANE)
    yield from _triple_moves(hand, cfg)
    yield from _plane_moves(hand, cfg)
    if cfg.allow_four_with_two:
        yield from _four_moves(hand, cfg)
    if hand[Rank.SMALL_JOKER] and hand[Rank.BIG_JOKER]:
        yield _body((Rank.SMALL_JOKER, Rank.BIG_JOKER), 1)


def _body(ranks: Iterable[int], copies: int) -> CountVec:
    counts = list(EMPTY_COUNTS)
    for rank in ranks:
        counts[rank] = copies
    return tuple(counts)


def _same_rank_vectors(hand: CountVec) -> Iterator[CountVec]:
    for rank, count in enumerate(hand):
        yield from _rank_vectors(rank, count)


def _rank_vectors(rank: int, count: int) -> Iterator[CountVec]:
    for copies in range(1, count + 1):
        yield _body((rank,), copies)


def _runs(hand: CountVec, copies: int, minimum: int) -> Iterator[CountVec]:
    for start in range(int(Rank.ACE) - minimum + 2):
        yield from _runs_from(hand, start, copies, minimum)


def _runs_from(
    hand: CountVec, start: int, copies: int, minimum: int
) -> Iterator[CountVec]:
    for end in range(start, int(Rank.ACE) + 1):
        if hand[end] < copies:
            break
        if end - start + 1 >= minimum:
            yield _body(range(start, end + 1), copies)


def _wing_supply(hand: CountVec, body: CountVec, cfg: RulesConfig) -> CountVec:
    remainder = tuple(held - used for held, used in zip(hand, body, strict=True))
    if cfg.kicker_same_rank_as_main:
        return remainder
    return tuple(
        _outside_body(count, body[rank]) for rank, count in enumerate(remainder)
    )


def _outside_body(count: int, used: int) -> int:
    if used:
        return 0
    return count


def _triple_moves(hand: CountVec, cfg: RulesConfig) -> Iterator[CountVec]:
    for rank, count in enumerate(hand):
        if count >= _TRIPLE_SIZE:
            body = _body((rank,), _TRIPLE_SIZE)
            supply = _wing_supply(hand, body, cfg)
            yield from _attach_singles(body, supply, 1)
            yield from _attach_pairs(body, supply, 1, cfg)


def _four_moves(hand: CountVec, cfg: RulesConfig) -> Iterator[CountVec]:
    for rank, count in enumerate(hand):
        if count == _BOMB_SIZE:
            body = _body((rank,), _BOMB_SIZE)
            supply = _wing_supply(hand, body, cfg)
            yield from _attach_singles(body, supply, _PAIR_SIZE)
            yield from _attach_pairs(body, supply, _PAIR_SIZE, cfg)


def _plane_moves(hand: CountVec, cfg: RulesConfig) -> Iterator[CountVec]:
    for body in _runs(hand, _TRIPLE_SIZE, _MIN_PLANE):
        length = sum(body) // _TRIPLE_SIZE
        supply = _wing_supply(hand, body, cfg)
        yield from _attach_singles(body, _single_wing_supply(supply, cfg), length)
        yield from _attach_pairs(body, supply, length, cfg)


def _single_wing_supply(supply: CountVec, cfg: RulesConfig) -> CountVec:
    if cfg.plane_wings_allow_bomb_cards:
        return supply
    return tuple(min(count, _TRIPLE_SIZE) for count in supply)


def _attach_singles(body: CountVec, supply: CountVec, size: int) -> Iterator[CountVec]:
    # 只组合所需张数的翅膀，非全手牌子集；相同点数的物理牌不产生不同动作。
    groups = (repeat(rank, count) for rank, count in enumerate(supply))
    pool = tuple(chain.from_iterable(groups))
    for wings in set(combinations(pool, size)):
        yield _add_cards(body, wings)


def _attach_pairs(
    body: CountVec, supply: CountVec, size: int, cfg: RulesConfig
) -> Iterator[CountVec]:
    # Q-005：每个普通点数只提供一对，不把四张同点牌拆为两对。
    pairs = [(rank, rank) for rank, count in enumerate(supply) if count >= _PAIR_SIZE]
    if cfg.allow_rocket_as_pair_kicker and all(supply[Rank.SMALL_JOKER :]):
        pairs.append((int(Rank.SMALL_JOKER), int(Rank.BIG_JOKER)))
    for wings in combinations(pairs, size):
        yield _add_cards(body, chain.from_iterable(wings))


def _add_cards(body: CountVec, wings: Iterable[int]) -> CountVec:
    counts = list(body)
    for rank in wings:
        counts[rank] += 1
    return tuple(counts)


def _sort_key(move: Move) -> tuple[int, int, tuple[int, ...], int]:
    order = tuple(PatternKind).index(move.kind)
    return order, move.main_rank, _kicker_ranks(move), move.length


def _kicker_ranks(move: Move) -> tuple[int, ...]:
    copies = {
        PatternKind.TRIPLE_WITH_SINGLE: _TRIPLE_SIZE,
        PatternKind.TRIPLE_WITH_PAIR: _TRIPLE_SIZE,
        PatternKind.PLANE_WITH_SINGLES: _TRIPLE_SIZE,
        PatternKind.PLANE_WITH_PAIRS: _TRIPLE_SIZE,
        PatternKind.FOUR_WITH_TWO_SINGLES: _BOMB_SIZE,
        PatternKind.FOUR_WITH_TWO_PAIRS: _BOMB_SIZE,
    }.get(move.kind)
    if copies is None:
        return ()
    body = dict.fromkeys(
        range(move.main_rank - move.length + 1, move.main_rank + 1), copies
    )
    groups = (
        repeat(rank, count - body.get(rank, 0)) for rank, count in enumerate(move.cards)
    )
    return tuple(chain.from_iterable(groups))
