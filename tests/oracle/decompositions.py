"""UD-001 的有限穷举：枚举默认规则下每一段可能的飞机主体，不用动作生成器。"""

from dataclasses import dataclass
from itertools import chain, repeat

from oracle.adapter import ENV_RANKS
from pkddz.core import Move, PatternKind

SEARCHED_BODY_RANGES = 66  # 3..A 内所有长度 2..12 的连续段。


@dataclass(frozen=True)
class Decomposition:
    """一个合法主体与剩余翅膀；Move 可以不是 Q-004 最终规范解释。"""

    move: Move
    body: tuple[int, ...]
    wings: tuple[int, ...]


def plane_decompositions(cards: tuple[int, ...]) -> list[Decomposition]:
    """穷举全部 66 段及裸/单/对三类剩余量，返回每个合法分解。

    UD-001 候选来自官方 type 11，含至少两个三张，且总数为 4n。
    该向量不可能是普通单/对/三/带牌、炸弹、顺子或连对；因此三类飞机
    覆盖所有可能解释，包括 12 张的四组裸飞机和三组带单竞争解释。
    默认主牌不能作翅膀、禁止四张同点单翅膀、对子不得拆四张或用双王。
    """
    found = []
    for length in range(2, 13):
        found.extend(_for_length(cards, length))
    return found


def _for_length(cards: tuple[int, ...], length: int) -> list[Decomposition]:
    kind = {
        length * 3: PatternKind.PLANE,
        length * 4: PatternKind.PLANE_WITH_SINGLES,
        length * 5: PatternKind.PLANE_WITH_PAIRS,
    }.get(sum(cards))
    found = [_at_start(cards, kind, start, length) for start in range(13 - length)]
    return [item for item in found if item is not None]


def _at_start(cards, kind, start, length) -> Decomposition | None:
    body_ranks = range(start, start + length)
    if kind is None or any(cards[rank] != 3 for rank in body_ranks):
        return None
    removed = dict.fromkeys(body_ranks, 3)
    wings = tuple(count - removed.get(rank, 0) for rank, count in enumerate(cards))
    if not _legal_wings(kind, wings, length):
        return None
    body = tuple(removed.get(rank, 0) for rank in range(len(cards)))
    move = Move(kind, start + length - 1, length, cards)
    return Decomposition(move, _env_cards(body), _env_cards(wings))


def _legal_wings(kind, wings, length) -> bool:
    if kind == PatternKind.PLANE:
        return not any(wings)
    if kind == PatternKind.PLANE_WITH_SINGLES:
        return sum(wings) == length and 4 not in wings
    return (
        sum(wings) == length * 2
        and all(count in (0, 2) for count in wings[:13])
        and wings[13:] == (0, 0)
    )


def _env_cards(cards: tuple[int, ...]) -> tuple[int, ...]:
    groups = (repeat(rank, count) for rank, count in zip(ENV_RANKS, cards, strict=True))
    return tuple(chain.from_iterable(groups))
