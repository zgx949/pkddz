"""core 层的牌型数据与已确定的识别步骤，不涉及压制关系。

当前为 T-02 阶段实现：Q-005 尚未裁决，暂不提供完整 classify 接口。
内部识别步骤只覆盖无需带牌规则的牌型及普通三带牌；候选选择落实 Q-004。
"""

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


def _classify_plain(vec: CountVec) -> Move | None:
    """识别有效 CountVec 中无需带牌的牌型；None 不代表完整牌型判定。"""
    ranks = tuple(rank for rank, count in enumerate(vec) if count)
    if not ranks:
        return Move(PatternKind.PASS, _PASS_MAIN_RANK, 1, vec)
    if len(ranks) == 1:
        return _same_rank_move(vec, ranks[0])
    if ranks == (Rank.SMALL_JOKER, Rank.BIG_JOKER):
        return Move(PatternKind.ROCKET, int(Rank.BIG_JOKER), 1, vec)
    return _classify_run(vec, ranks)


def _same_rank_move(vec: CountVec, rank: int) -> Move | None:
    kinds = {
        1: PatternKind.SINGLE,
        _PAIR_SIZE: PatternKind.PAIR,
        _TRIPLE_SIZE: PatternKind.TRIPLE,
        _BOMB_SIZE: PatternKind.BOMB,
    }
    kind = kinds.get(vec[rank])
    if kind is None:
        return None
    return Move(kind, rank, 1, vec)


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
    """识别三张加一张或普通同点对子；不裁决王炸作对子开关的适用范围。"""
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


def _classify_four_with_distinct_kickers(
    vec: CountVec, cfg: RulesConfig
) -> Move | None:
    """只识别带两个异点单张或普通异点对子的四带二步骤。"""
    if not cfg.allow_four_with_two:
        return None
    ranks = tuple(rank for rank, count in enumerate(vec) if count)
    main = tuple(rank for rank in ranks if vec[rank] == _BOMB_SIZE)
    if len(main) != 1 or len(ranks) != _TRIPLE_SIZE:
        return None
    kickers = tuple(vec[rank] for rank in ranks if rank != main[0])
    kinds: dict[tuple[int, ...], PatternKind] = {
        (1, 1): PatternKind.FOUR_WITH_TWO_SINGLES,
        (_PAIR_SIZE, _PAIR_SIZE): PatternKind.FOUR_WITH_TWO_PAIRS,
    }
    kind = kinds.get(kickers)
    if kind is None:
        return None
    return Move(kind, main[0], 1, vec)


def _plane_remainders(
    vec: CountVec, length: int, cfg: RulesConfig
) -> list[tuple[int, CountVec]]:
    """枚举飞机主牌段及剩余牌，不判断尚待 Q-005 裁决的翅膀形状。"""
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
    """仅选择已确认合法的飞机候选；不判断任何 Q-005 带牌边界。"""
    return min(candidates, key=_plane_priority, default=None)


def _plane_priority(move: Move) -> tuple[int, int, int]:
    # Q-004：先裸飞机，再带单，再带对；同型先长段，再最大主点数。
    priority = {
        PatternKind.PLANE: 0,
        PatternKind.PLANE_WITH_SINGLES: 1,
        PatternKind.PLANE_WITH_PAIRS: 2,
    }
    return (priority[move.kind], -move.length, -move.main_rank)
