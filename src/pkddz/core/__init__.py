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
from pkddz.core.compare import can_beat
from pkddz.core.movegen import legal_moves
from pkddz.core.patterns import Move, PatternKind, classify
from pkddz.core.rules_config import RulesConfig
from pkddz.core.scoring import (
    ShowFactors,
    Side,
    official_scores,
    show_multiplier,
    show_scores,
)

__all__ = [
    "DECK_SIZE",
    "EMPTY_COUNTS",
    "RANK_COUNT",
    "RANK_SYMBOLS",
    "CardId",
    "CountVec",
    "Move",
    "ParseError",
    "PatternKind",
    "Rank",
    "RulesConfig",
    "ShowFactors",
    "Side",
    "can_beat",
    "card_id_to_rank",
    "classify",
    "legal_moves",
    "official_scores",
    "parse",
    "rank_to_card_ids",
    "show_multiplier",
    "show_scores",
    "to_text",
]
