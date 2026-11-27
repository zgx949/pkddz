"""牌面编码的契约测试：只验证牌与计数，不提前识别牌型。"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from pkddz.core import (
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

EXPECTED_RANKS = (
    Rank.THREE,
    Rank.FOUR,
    Rank.FIVE,
    Rank.SIX,
    Rank.SEVEN,
    Rank.EIGHT,
    Rank.NINE,
    Rank.TEN,
    Rank.JACK,
    Rank.QUEEN,
    Rank.KING,
    Rank.ACE,
    Rank.TWO,
    Rank.SMALL_JOKER,
    Rank.BIG_JOKER,
)
DECK_RANK_SYMBOLS = "3333444455556666777788889999TTTTJJJJQQQQKKKKAAAA2222XD"
FULL_DECK_COUNTS = (4,) * 13 + (1, 1)


def _expected_counts(canonical: str) -> CountVec:
    """用规范字符的出现次数构造独立期望值。"""
    return tuple(canonical.count(symbol) for symbol in RANK_SYMBOLS)


def test_deck_constants() -> None:
    assert RANK_SYMBOLS == "3456789TJQKA2XD"
    assert RANK_COUNT == 15
    assert DECK_SIZE == 54
    assert EMPTY_COUNTS == (0,) * 15
    assert isinstance(EMPTY_COUNTS, tuple)
    assert tuple(Rank) == EXPECTED_RANKS


@pytest.mark.parametrize(
    "index, rank", tuple(enumerate(EXPECTED_RANKS)), ids=RANK_SYMBOLS
)
def test_rank_indices_and_single_card_counts(index: int, rank: Rank) -> None:
    assert rank.value == index
    assert parse(RANK_SYMBOLS[index]) == (0,) * index + (1,) + (0,) * (14 - index)


@pytest.mark.parametrize(
    "card_id, symbol",
    [
        pytest.param(CardId(card_id), symbol, id=f"card-{card_id}")
        for card_id, symbol in enumerate(DECK_RANK_SYMBOLS)
    ],
)
def test_all_card_ids_map_to_rank(card_id: CardId, symbol: str) -> None:
    rank = card_id_to_rank(card_id)
    assert isinstance(rank, Rank)
    assert RANK_SYMBOLS[rank] == symbol


@pytest.mark.parametrize("rank", EXPECTED_RANKS, ids=RANK_SYMBOLS)
def test_rank_to_card_ids_preserves_suit_order(rank: Rank) -> None:
    card_ids = rank_to_card_ids(rank)
    expected = tuple(
        CardId(card_id)
        for card_id in range(DECK_SIZE)
        if DECK_RANK_SYMBOLS[card_id] == RANK_SYMBOLS[rank]
    )
    assert isinstance(card_ids, tuple)
    assert card_ids == expected
    assert all(card_id_to_rank(card_id) == rank for card_id in card_ids)


@pytest.mark.parametrize(
    "card_id",
    [-1, 54, True, False, 1.0, "0", None],
    ids=["negative", "past-deck", "true", "false", "float", "text", "none"],
)
def test_invalid_card_id_is_rejected(card_id: object) -> None:
    with pytest.raises(ValueError):
        card_id_to_rank(card_id)


@pytest.mark.parametrize(
    "rank",
    [-1, 0, 15, True, 0.0, "3", None],
    ids=["negative", "plain-int", "past-ranks", "bool", "float", "text", "none"],
)
def test_rank_mapping_requires_rank_enum(rank: object) -> None:
    with pytest.raises(ValueError):
        rank_to_card_ids(rank)


@pytest.mark.parametrize(
    "text, canonical",
    [
        pytest.param("43 3,5,3", "33345", id="unordered-and-separated"),
        pytest.param("3，4", "34", id="fullwidth-comma"),
        pytest.param("3、4", "34", id="ideographic-comma"),
        pytest.param("3，10、bj rj,\tA", "3TAXD", id="mixed-token-separators"),
        pytest.param("tjqkaxd", "TJQKAXD", id="lowercase"),
        pytest.param("10,T,10,t", "TTTT", id="ten-alias"),
        pytest.param("bj,rJ", "XD", id="english-jokers"),
        pytest.param("大王小王", "XD", id="chinese-jokers"),
        pytest.param("10bjrJ", "TXD", id="adjacent-english-aliases"),
        pytest.param("小王10j", "TJX", id="adjacent-mixed-aliases"),
        pytest.param("BJ10a", "TAX", id="adjacent-aliases-and-rank"),
        pytest.param("dX", "XD", id="short-jokers"),
        pytest.param("3\t4\n5\r6\u30007", "34567", id="all-whitespace"),
        pytest.param("2ADXTJQK9876543", "3456789TJQKA2XD", id="rank-order"),
        pytest.param("345", "345", id="pattern-validation-is-separate"),
        pytest.param(DECK_RANK_SYMBOLS, DECK_RANK_SYMBOLS, id="full-deck"),
    ],
)
def test_parse_normalizes_supported_notation(text: str, canonical: str) -> None:
    counts = parse(text)
    assert isinstance(counts, tuple)
    assert counts == _expected_counts(canonical)
    assert to_text(counts) == canonical


@pytest.mark.parametrize(
    "text",
    ["PASS", "pass", "pAsS", "过", "不出", " , pass, \n", "，pass、", "、不出，"],
    ids=[
        "canonical",
        "lowercase",
        "mixed-case",
        "chinese-pass",
        "chinese-skip",
        "spaced",
        "chinese-separators",
        "chinese-alias-with-separators",
    ],
)
def test_pass_has_empty_counts(text: str) -> None:
    assert parse(text) == EMPTY_COUNTS
    assert to_text(parse(text)) == "PASS"


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("", id="empty"),
        pytest.param(" \t\n", id="whitespace-only"),
        pytest.param(", ,", id="separators-only"),
        pytest.param("， 、\t", id="chinese-separators-only"),
        pytest.param("0", id="zero"),
        pytest.param("1", id="incomplete-ten"),
        pytest.param("B", id="incomplete-english-joker"),
        pytest.param("小", id="incomplete-chinese-joker"),
        pytest.param("3!", id="punctuation"),
        pytest.param("3；4", id="unsupported-semicolon"),
        pytest.param("3\u200b4", id="unsupported-zero-width-space"),
        pytest.param("三", id="unsupported-rank-alias"),
        pytest.param("33333", id="too-many-normal-cards"),
        pytest.param("XX", id="duplicate-small-joker"),
        pytest.param("大王RJ", id="duplicate-big-joker-aliases"),
        pytest.param("PASS3", id="pass-and-card"),
        pytest.param("过3", id="chinese-pass-and-card"),
        pytest.param("PASSPASS", id="repeated-pass"),
        pytest.param("3，PASS", id="card-and-separated-pass"),
        pytest.param("不出、3", id="separated-pass-and-card"),
        pytest.param("PASS,过", id="mixed-pass-aliases"),
        pytest.param("3333，3", id="normal-limit-across-separators"),
        pytest.param("小王，BJ", id="small-joker-limit-across-separators"),
        pytest.param("大王、RJ", id="big-joker-limit-across-separators"),
    ],
)
def test_parse_rejects_invalid_input(text: str) -> None:
    with pytest.raises(ParseError):
        parse(text)


@pytest.mark.parametrize(
    "separator",
    [",", "，", "、", " ", "\t", "\n", "\r", "\v", "\f", "\u3000", "\u00a0"],
    ids=[
        "ascii-comma",
        "fullwidth-comma",
        "ideographic-comma",
        "space",
        "tab",
        "newline",
        "carriage-return",
        "vertical-tab",
        "form-feed",
        "fullwidth-space",
        "nonbreaking-space",
    ],
)
def test_separators_preserve_complete_tokens(separator: str) -> None:
    text = separator * 2 + separator.join(("3", "10", "bj", "RJ", "a", "2", "4"))
    counts = parse(text + separator)
    assert counts == _expected_counts("34TA2XD")
    assert to_text(counts) == "34TA2XD"


@pytest.mark.parametrize(
    "separator",
    [",", "，", "、", " ", "\t", "\n", "\u3000"],
    ids=[
        "ascii-comma",
        "fullwidth-comma",
        "ideographic-comma",
        "space",
        "tab",
        "newline",
        "fullwidth-space",
    ],
)
@pytest.mark.parametrize(
    "parts",
    [
        pytest.param(("1", "0"), id="ten"),
        pytest.param(("B", "J"), id="small-english-joker"),
        pytest.param(("R", "J"), id="big-english-joker"),
        pytest.param(("小", "王"), id="small-chinese-joker"),
        pytest.param(("大", "王"), id="big-chinese-joker"),
        pytest.param(("P", "A", "S", "S"), id="pass-characters"),
        pytest.param(("PA", "SS"), id="pass-fragments"),
        pytest.param(("不", "出"), id="chinese-pass"),
    ],
)
def test_separators_cannot_split_aliases(
    separator: str, parts: tuple[str, ...]
) -> None:
    with pytest.raises(ParseError):
        parse(separator.join(parts))


@pytest.mark.parametrize(
    "counts, expected",
    [
        pytest.param(EMPTY_COUNTS, "PASS", id="empty"),
        pytest.param((4,) + (0,) * 14, "3333", id="four-of-rank"),
        pytest.param((0,) * 13 + (1, 1), "XD", id="jokers"),
        pytest.param(FULL_DECK_COUNTS, DECK_RANK_SYMBOLS, id="full-deck"),
    ],
)
def test_to_text_uses_canonical_order(counts: CountVec, expected: str) -> None:
    assert to_text(counts) == expected


@pytest.mark.parametrize(
    "counts",
    [
        pytest.param([0] * 15, id="mutable-list"),
        pytest.param(None, id="not-a-vector"),
        pytest.param((0,) * 14, id="too-short"),
        pytest.param((0,) * 16, id="too-long"),
        pytest.param((-1,) + (0,) * 14, id="negative-count"),
        pytest.param((5,) + (0,) * 14, id="too-many-normal-cards"),
        pytest.param((0,) * 13 + (2, 0), id="too-many-small-jokers"),
        pytest.param((0,) * 14 + (2,), id="too-many-big-jokers"),
        pytest.param((True,) + (0,) * 14, id="bool-count"),
        pytest.param((1.0,) + (0,) * 14, id="float-count"),
        pytest.param(("1",) + (0,) * 14, id="text-count"),
    ],
)
def test_to_text_rejects_invalid_counts(counts: object) -> None:
    with pytest.raises(ValueError):
        to_text(counts)


@given(
    normal_counts=st.lists(
        st.integers(min_value=0, max_value=4), min_size=13, max_size=13
    ),
    small_joker=st.integers(min_value=0, max_value=1),
    big_joker=st.integers(min_value=0, max_value=1),
    separator=st.sampled_from((",", "，", "、", " ", "\t", "\u3000")),
)
def test_valid_counts_round_trip(
    normal_counts: list[int], small_joker: int, big_joker: int, separator: str
) -> None:
    counts: CountVec = (*normal_counts, small_joker, big_joker)
    canonical = to_text(counts)
    assert parse(canonical) == counts
    if counts != EMPTY_COUNTS:
        assert parse(separator.join(canonical)) == counts
