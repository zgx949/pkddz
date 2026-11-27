"""core 层的牌面编码与解析：具体牌 ID、点数和计数向量之间的转换。"""

from enum import IntEnum
from typing import NewType


class Rank(IntEnum):
    """按斗地主点数升序定义索引，花色不影响点数（FR-RULE-06）。"""

    THREE = 0
    FOUR = 1
    FIVE = 2
    SIX = 3
    SEVEN = 4
    EIGHT = 5
    NINE = 6
    TEN = 7
    JACK = 8
    QUEEN = 9
    KING = 10
    ACE = 11
    TWO = 12
    SMALL_JOKER = 13
    BIG_JOKER = 14


CardId = NewType("CardId", int)
type CountVec = tuple[int, ...]

RANK_SYMBOLS = "3456789TJQKA2XD"
RANK_COUNT = len(RANK_SYMBOLS)
DECK_SIZE = 54
EMPTY_COUNTS: CountVec = (0,) * RANK_COUNT

_SUITS_PER_RANK = 4
_REGULAR_CARD_COUNT = int(Rank.SMALL_JOKER) * _SUITS_PER_RANK
_COUNT_LIMITS = (_SUITS_PER_RANK,) * int(Rank.SMALL_JOKER) + (1, 1)
_PASS_ALIASES = frozenset(("PASS", "过", "不出"))
_CARD_ALIASES = (("10", "T"), ("小王", "X"), ("大王", "D"), ("BJ", "X"), ("RJ", "D"))


class ParseError(ValueError):
    """输入无法解析为牌面或 PASS 时抛出的领域异常。"""


def card_id_to_rank(card_id: CardId) -> Rank:
    """将具体牌 ID 转为点数索引。

    Args:
        card_id: 0–53 的整数；0–51 按点数、花色排列，52/53 为小王/大王。

    Returns:
        忽略花色后的点数。

    Raises:
        ValueError: ID 不是整数（含布尔值）或超出范围。
    """
    if type(card_id) is not int or not 0 <= card_id < DECK_SIZE:
        raise ValueError("具体牌 ID 必须是 0–53 的整数")
    if card_id >= _REGULAR_CARD_COUNT:
        return Rank(Rank.SMALL_JOKER + card_id - _REGULAR_CARD_COUNT)
    return Rank(card_id // _SUITS_PER_RANK)


def rank_to_card_ids(rank: Rank) -> tuple[CardId, ...]:
    """列出一个点数对应的全部具体牌 ID。

    Args:
        rank: 斗地主点数枚举。

    Returns:
        普通牌按 ♠♥♣♦ 顺序返回四个 ID；小王、大王各返回一个 ID。

    Raises:
        ValueError: 参数不是 Rank 枚举值。
    """
    if not isinstance(rank, Rank):
        raise ValueError("点数必须是 Rank 枚举值")
    if rank >= Rank.SMALL_JOKER:
        return (CardId(_REGULAR_CARD_COUNT + rank - Rank.SMALL_JOKER),)
    start_id = rank * _SUITS_PER_RANK
    return tuple(CardId(start_id + suit) for suit in range(_SUITS_PER_RANK))


def parse(text: str) -> CountVec:
    """解析排序无关的牌面文本，容错规则见 05 接口契约 §1。

    Args:
        text: 牌面串或 PASS；完整牌面/别名之间可用空白、,、，、顿号分隔，
            不区分大小写，接受 10、小王/BJ、大王/RJ 和 过/不出 等别名。

    Returns:
        长度 15 的不可变计数向量；PASS 对应全零向量。
        此处只校验牌面及物理张数，牌型合法性由 classify 判断。

    Raises:
        ParseError: 输入为空、存在未知字符、别名被拆开或超出物理张数。
    """
    normalized = _normalize(text)
    if normalized in _PASS_ALIASES:
        return EMPTY_COUNTS
    if not normalized:
        raise ParseError("牌面不能为空；不出请使用 PASS")
    return _parse_counts(normalized)


def to_text(vec: CountVec) -> str:
    """将计数向量转为点数升序的规范文本。

    Args:
        vec: 长度 15 的元组；普通点数计数为 0–4，两个王各为 0–1。

    Returns:
        使用 3456789TJQKA2XD 编码的牌面串；全零向量输出 PASS。

    Raises:
        ValueError: 向量不是元组、长度错误、计数不是整数或超出物理张数。
    """
    _validate_counts(vec)
    text = "".join(
        symbol * count for symbol, count in zip(RANK_SYMBOLS, vec, strict=True)
    )
    if not text:
        return "PASS"
    return text


def _normalize(text: str) -> str:
    for separator in ",，、":
        text = text.replace(separator, " ")
    return "".join(_normalize_segment(segment) for segment in text.upper().split())


def _normalize_segment(text: str) -> str:
    if text in _PASS_ALIASES:
        return text
    for alias, symbol in _CARD_ALIASES:
        text = text.replace(alias, symbol)
    # Q-003 B：先校验每段的完整别名，避免跨分隔符把 1 0 等片段重新拼成牌。
    _parse_counts(text)
    return text


def _parse_counts(text: str) -> CountVec:
    counts = [0] * RANK_COUNT
    for symbol in text:
        rank = RANK_SYMBOLS.find(symbol)
        if rank < 0:
            raise ParseError(f"无法解析牌面字符：{symbol}")
        counts[rank] += 1
        if counts[rank] > _COUNT_LIMITS[rank]:
            raise ParseError(f"点数 {symbol} 超过物理张数上限 {_COUNT_LIMITS[rank]}")
    return tuple(counts)


def _validate_counts(vec: CountVec) -> None:
    if not isinstance(vec, tuple) or len(vec) != RANK_COUNT:
        raise ValueError(f"计数向量必须是长度 {RANK_COUNT} 的元组")
    for rank, count in enumerate(vec):
        if type(count) is not int or not 0 <= count <= _COUNT_LIMITS[rank]:
            raise ValueError(
                f"点数 {RANK_SYMBOLS[rank]} 的计数必须是物理张数范围内的整数"
            )
