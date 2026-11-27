"""core 层的纯牌型识别：执行 FR-RULE-01/03 及 Q-004/005 裁决。"""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum, auto

from pkddz.core.cards import CountVec, Rank, to_text
from pkddz.core.rules_config import RulesConfig

_PAIR_SIZE = 2
_TRIPLE_SIZE = 3
_BOMB_SIZE = 4
_MIN_STRAIGHT_LENGTH = 5
_MIN_PAIR_STRAIGHT_LENGTH = 3
_MIN_PLANE_LENGTH = 2
_PASS_MAIN_RANK = -1


class PatternKind(StrEnum):
    """冻结接口 §2 的牌型名，声明顺序与契约一致。"""

    PASS = auto()
    SINGLE = "single"
    PAIR = "pair"
    TRIPLE = "triple"
    TRIPLE_WITH_SINGLE = "triple_with_single"
    TRIPLE_WITH_PAIR = "triple_with_pair"
    STRAIGHT = "straight"
    PAIR_STRAIGHT = "pair_straight"
    PLANE = "plane"
    PLANE_WITH_SINGLES = "plane_with_singles"
    PLANE_WITH_PAIRS = "plane_with_pairs"
    FOUR_WITH_TWO_SINGLES = "four_with_two_singles"
    FOUR_WITH_TWO_PAIRS = "four_with_two_pairs"
    BOMB = "bomb"
    ROCKET = "rocket"


@dataclass(frozen=True)
class Move:
    """保存牌型的不可变内部表示（架构 §4），不执行牌型校验。

    Attributes:
        kind: 冻结接口中的牌型枚举。
        main_rank: 主牌点数索引；连续段取最大索引，PASS=-1、王炸=14。
        length: 顺子张数、连对对数、飞机三张组数；其他为 1。
        cards: 原始 CountVec，不包含具体花色。
    """

    kind: PatternKind
    main_rank: int
    length: int
    cards: CountVec

    @property
    def text(self) -> str:
        """返回冻结接口 §2 使用的规范牌面文本。

        Raises:
            ValueError: cards 不是满足 T-01 物理张数约束的计数向量。
        """
        return to_text(self.cards)


def classify(vec: CountVec, cfg: RulesConfig) -> Move | None:
    """识别计数向量，按 Q-004 返回唯一且确定的牌型。

    Args:
        vec: T-01 的 CountVec；全零向量表示 PASS。
        cfg: FR-RULE-03 的地方规则开关，默认值由 RulesConfig 定义。

    Returns:
        合法牌型的不可变 Move；物理计数无效或不符合任何牌型时返回 None。
        不校验手牌归属或压制关系。连续主牌段取最大点数索引；多解飞机
        优先裸飞机、带单、带对，同型优先较长主牌段、较大主点数。
    """
    try:
        to_text(vec)
    except ValueError:
        return None
    plain = _classify_plain(vec)
    if plain is not None:
        return plain
    for classifier in (_classify_triple, _classify_four, _classify_winged_plane):
        move = classifier(vec, cfg)
        if move is not None:
            return move
    return None


def _classify_plain(vec: CountVec) -> Move | None:
    """识别有效 CountVec 中无需带牌的牌型，裸飞机优先于带翅膀解释。"""
    ranks = tuple(rank for rank, count in enumerate(vec) if count)
    if not ranks:
        return Move(PatternKind.PASS, _PASS_MAIN_RANK, 1, vec)
    if len(ranks) == 1:
        return _same_rank_move(vec, ranks[0])
    if ranks == (Rank.SMALL_JOKER, Rank.BIG_JOKER):
        return Move(PatternKind.ROCKET, int(Rank.BIG_JOKER), 1, vec)
    return _classify_run(vec, ranks)


def _same_rank_move(vec: CountVec, rank: int) -> Move:
    kinds = {
        1: PatternKind.SINGLE,
        _PAIR_SIZE: PatternKind.PAIR,
        _TRIPLE_SIZE: PatternKind.TRIPLE,
        _BOMB_SIZE: PatternKind.BOMB,
    }
    return Move(kinds[vec[rank]], rank, 1, vec)


def _classify_run(vec: CountVec, ranks: tuple[int, ...]) -> Move | None:
    # FR-RULE-01：连续段不能含 2 或王；Q-004：主点数取最大索引。
    if ranks[-1] > Rank.ACE or ranks[-1] - ranks[0] + 1 != len(ranks):
        return None
    count = vec[ranks[0]]
    if any(vec[rank] != count for rank in ranks):
        return None
    rules = {
        1: (PatternKind.STRAIGHT, _MIN_STRAIGHT_LENGTH),
        _PAIR_SIZE: (PatternKind.PAIR_STRAIGHT, _MIN_PAIR_STRAIGHT_LENGTH),
        _TRIPLE_SIZE: (PatternKind.PLANE, _MIN_PLANE_LENGTH),
    }
    rule = rules.get(count)
    if rule is None or len(ranks) < rule[1]:
        return None
    return Move(rule[0], ranks[-1], len(ranks), vec)


def _classify_triple_with_ordinary_kicker(vec: CountVec) -> Move | None:
    """识别三张加一张或普通同点对子。"""
    ranks = tuple(rank for rank, count in enumerate(vec) if count)
    if len(ranks) != _PAIR_SIZE:
        return None
    main = tuple(rank for rank in ranks if vec[rank] == _TRIPLE_SIZE)
    if len(main) != 1:
        return None
    kicker_rank = next(rank for rank in ranks if rank != main[0])
    kinds = {
        1: PatternKind.TRIPLE_WITH_SINGLE,
        _PAIR_SIZE: PatternKind.TRIPLE_WITH_PAIR,
    }
    kind = kinds.get(vec[kicker_rank])
    if kind is None:
        return None
    return Move(kind, main[0], 1, vec)


def _classify_triple(vec: CountVec, cfg: RulesConfig) -> Move | None:
    ordinary = _classify_triple_with_ordinary_kicker(vec)
    if ordinary is not None:
        return ordinary
    if not cfg.allow_rocket_as_pair_kicker or sum(vec) != _TRIPLE_SIZE + _PAIR_SIZE:
        return None
    triples = tuple(rank for rank, count in enumerate(vec) if count == _TRIPLE_SIZE)
    if len(triples) == 1 and vec[Rank.SMALL_JOKER :] == (1, 1):
        return Move(PatternKind.TRIPLE_WITH_PAIR, triples[0], 1, vec)
    return None


def _classify_four(vec: CountVec, cfg: RulesConfig) -> Move | None:
    if not cfg.allow_four_with_two or sum(vec) not in (
        _BOMB_SIZE + _PAIR_SIZE,
        _BOMB_SIZE + _PAIR_SIZE * _PAIR_SIZE,
    ):
        return None
    mains = tuple(rank for rank, count in enumerate(vec) if count == _BOMB_SIZE)
    for main in mains:
        remainder = (*vec[:main], 0, *vec[main + 1 :])
        kind = _four_kicker_kind(remainder, cfg)
        if kind is not None:
            return Move(kind, main, 1, vec)
    return None


def _four_kicker_kind(remainder: CountVec, cfg: RulesConfig) -> PatternKind | None:
    # Q-005：四带二单可带一对；四带二对的两对必须异点。
    if sum(remainder) == _PAIR_SIZE:
        return PatternKind.FOUR_WITH_TWO_SINGLES
    if _is_pair_kickers(remainder, cfg):
        return PatternKind.FOUR_WITH_TWO_PAIRS
    return None


def _is_pair_kickers(vec: CountVec, cfg: RulesConfig) -> bool:
    # Q-005：即使允许炸弹翅膀，也不能将四张同点牌拆成两对。
    regular_pairs = all(count in (0, _PAIR_SIZE) for count in vec[: Rank.SMALL_JOKER])
    jokers = vec[Rank.SMALL_JOKER :]
    allowed_jokers = jokers == (0, 0) or (
        cfg.allow_rocket_as_pair_kicker and jokers == (1, 1)
    )
    return regular_pairs and allowed_jokers


def _classify_winged_plane(vec: CountVec, cfg: RulesConfig) -> Move | None:
    singles = _plane_kind_candidates(vec, cfg, PatternKind.PLANE_WITH_SINGLES)
    pairs = _plane_kind_candidates(vec, cfg, PatternKind.PLANE_WITH_PAIRS)
    return _preferred_plane((*singles, *pairs))


def _plane_kind_candidates(
    vec: CountVec, cfg: RulesConfig, kind: PatternKind
) -> list[Move]:
    cards_per_group = {
        PatternKind.PLANE_WITH_SINGLES: _TRIPLE_SIZE + 1,
        PatternKind.PLANE_WITH_PAIRS: _TRIPLE_SIZE + _PAIR_SIZE,
    }[kind]
    total = sum(vec)
    if total % cards_per_group:
        return []
    length = total // cards_per_group
    return [
        Move(kind, main_rank, length, vec)
        for main_rank, remainder in _plane_remainders(vec, length, cfg)
        if _is_plane_wings(remainder, kind, cfg)
    ]


def _is_plane_wings(vec: CountVec, kind: PatternKind, cfg: RulesConfig) -> bool:
    if kind == PatternKind.PLANE_WITH_PAIRS:
        return _is_pair_kickers(vec, cfg)
    # FR-RULE-03 / Q-005：单翅膀可同点，四张同点翅膀由配置控制。
    return cfg.plane_wings_allow_bomb_cards or _BOMB_SIZE not in vec


def _plane_remainders(
    vec: CountVec, length: int, cfg: RulesConfig
) -> list[tuple[int, CountVec]]:
    """枚举飞机主牌段及剩余牌，翅膀规则由调用方判断。"""
    if not _MIN_PLANE_LENGTH <= length <= int(Rank.ACE) + 1:
        return []
    candidates = []
    for start in range(int(Rank.ACE) - length + 2):
        remainder = _subtract_plane_body(vec, start, length, cfg)
        if remainder is not None:
            candidates.append((start + length - 1, remainder))
    return candidates


def _subtract_plane_body(
    vec: CountVec, start: int, length: int, cfg: RulesConfig
) -> CountVec | None:
    body = range(start, start + length)
    if any(vec[rank] < _TRIPLE_SIZE for rank in body):
        return None
    # FR-RULE-03：默认不允许把主牌点数多出的第四张作为带牌。
    if not cfg.kicker_same_rank_as_main and any(
        vec[rank] != _TRIPLE_SIZE for rank in body
    ):
        return None
    removed = dict.fromkeys(body, _TRIPLE_SIZE)
    return tuple(count - removed.get(rank, 0) for rank, count in enumerate(vec))


def _preferred_plane(candidates: Iterable[Move]) -> Move | None:
    """按 Q-004 的优先级选择已确认合法的飞机候选。"""
    return min(candidates, key=_plane_priority, default=None)


def _plane_priority(move: Move) -> tuple[int, int, int]:
    # Q-004：先裸飞机，再带单，再带对；同型先长段，再最大主点数。
    priority = {
        PatternKind.PLANE: 0,
        PatternKind.PLANE_WITH_SINGLES: 1,
        PatternKind.PLANE_WITH_PAIRS: 2,
    }
    return (priority[move.kind], -move.length, -move.main_rank)
