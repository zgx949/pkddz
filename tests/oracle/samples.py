"""独立于生产生成器的固定种子局面与规则边界样本。"""

from functools import partial
from hashlib import sha256

from oracle.adapter import ENV_RANKS, Position

SEED = 20261128
RANDOM_POSITIONS = 10_000
PREVIOUS = (
    "3",
    "33",
    "333",
    "3333",
    "XD",
    "3334",
    "33344",
    "34567",
    "334455",
    "333444",
    "33344455",
    "3334445566",
    "333344",
    "33334455",
    "3456789TJQKA",
    "33445566778899TTJJQQ",
    "333444555666777888",
    "333444555666777889TX",
    "333444555666778899TT",
    "333444555666",
    "3334445556667778",
)
SYMBOLS = "3456789TJQKA2XD"
DECK = (*(ENV_RANKS[card // 4] for card in range(52)), 20, 30)


def cards(text: str) -> tuple[int, ...]:
    """把固定夹具的规范文本编码为 DouZero 点数，不使用项目 parse。"""
    return tuple(ENV_RANKS[SYMBOLS.index(symbol)] for symbol in text)


def random_positions() -> list[Position]:
    """生成恰好 10,000 个局面，首出/应手各半，手牌与上手物理可共存。"""
    # SHA-256 排序产生确定性洗牌，不依赖 Python 随机库版本或全局随机状态。
    return [_random_position(index) for index in range(RANDOM_POSITIONS)]


def _random_position(index: int) -> Position:
    previous = ()
    if index % 2:
        previous = _shifted_previous(index // 2)
    permutation = sorted(range(len(DECK)), key=partial(_sample_key, index))
    remaining = [DECK[card] for card in permutation]
    for rank in previous:
        remaining.remove(rank)
    size = 1 + _sample_key(index, "size")[0] % 20
    hand = tuple(sorted(remaining[:size]))
    return Position(hand, previous)


def _shifted_previous(index: int) -> tuple[int, ...]:
    previous = cards(PREVIOUS[index % len(PREVIOUS)])
    regular = [rank for rank in previous if rank < 17]
    if not regular or 17 in previous:
        return previous
    shift = _sample_key(index, "shift")[0] % (15 - max(regular))
    return tuple(_shift_rank(rank, shift) for rank in previous)


def _shift_rank(rank: int, shift: int) -> int:
    if rank < 17:
        return rank + shift
    return rank


def _sample_key(index: int, item: int | str) -> bytes:
    return sha256(f"{SEED}:{index}:{item}".encode()).digest()
