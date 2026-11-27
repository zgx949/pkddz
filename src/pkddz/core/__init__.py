"""斗地主规则引擎：牌、牌型、压制、出牌生成、计分。纯函数，不依赖其他包。"""

from pkddz.core.cards import (
    DECK_SIZE,
    EMPTY_COUNTS,
    RANK_COUNT,
    RANK_SYMBOLS,
    CardId,
    CountVec,
    ParseError,
    Rank,
    card_id_to_rank,
    parse,
    rank_to_card_ids,
    to_text,
)

__all__ = [
    "DECK_SIZE",
    "EMPTY_COUNTS",
    "RANK_COUNT",
    "RANK_SYMBOLS",
    "CardId",
    "CountVec",
    "ParseError",
    "Rank",
    "card_id_to_rank",
    "parse",
    "rank_to_card_ids",
    "to_text",
]
