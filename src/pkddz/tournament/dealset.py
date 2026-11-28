"""tournament 边界层的牌组集生成、规范序列化与文件校验（FR-TOUR-01）。

Q-008 的 schema1 保存三手各 17 张和独立底牌；引擎生成 Dealt 时才合并地主底牌。
随机源局限于本模块，core 保持纯规则计算。
"""

from __future__ import annotations

import hashlib
import itertools
import json
import random
from dataclasses import dataclass
from pathlib import Path

from pkddz.core import DECK_SIZE, CardId

_VERSION = 1
_HAND_SIZE = 17
_BOTTOM_SIZE = 3
_SEAT_COUNT = 3
_DEALT_COUNT = _HAND_SIZE * _SEAT_COUNT
_LANDLORD_SEAT = 0
_DEAL_FIELDS = frozenset(("idx", "hands", "bottom", "landlord_seat"))
_DEALSET_FIELDS = frozenset(("version", "seed", "count", "deals"))


@dataclass(frozen=True)
class Deal:
    """一副不可变的 schema1 发牌，idx 是牌组集内从零开始的索引。

    hands 为三手各 17 张的具体牌 ID 元组，bottom 为独立的三张底牌；
    landlord_seat 固定为 0。非法索引、容器、张数或牌 ID 抛 ValueError。
    """

    idx: int
    hands: tuple[tuple[CardId, ...], ...]
    bottom: tuple[CardId, ...]
    landlord_seat: int

    def __post_init__(self) -> None:
        """校验 54 张具体牌恰好分配一次，防止底牌被重复计入手牌。"""
        if type(self.idx) is not int or self.idx < 0:
            raise ValueError("牌组 idx 必须是非负整数")
        if type(self.landlord_seat) is not int or self.landlord_seat != 0:
            raise ValueError("schema1 的地主座位必须为 0")
        if not isinstance(self.hands, tuple) or len(self.hands) != _SEAT_COUNT:
            raise ValueError("hands 必须是三手牌的元组")
        for hand in self.hands:
            _validate_cards(hand, _HAND_SIZE)
        _validate_cards(self.bottom, _BOTTOM_SIZE)
        cards = (*itertools.chain.from_iterable(self.hands), *self.bottom)
        if set(cards) != set(range(DECK_SIZE)):
            raise ValueError("手牌与底牌必须恰好包含 0–53 各一次")


@dataclass(frozen=True)
class DealSet:
    """带文本主种子与顺序牌组的不可变集合，数量由 deals 长度确定。

    seed 必须是 str，deals 必须是非空元组，idx 必须连续且从零开始；
    不满足这些约束时抛 ValueError。
    """

    seed: str
    deals: tuple[Deal, ...]

    def __post_init__(self) -> None:
        """保留种子文本并校验牌组顺序，避免 ID 对应到错误索引。"""
        if not isinstance(self.seed, str):
            raise ValueError("主种子必须是字符串")
        if not isinstance(self.deals, tuple) or not self.deals:
            raise ValueError("deals 必须是非空元组")
        for idx, deal in enumerate(self.deals):
            if not isinstance(deal, Deal) or deal.idx != idx:
                raise ValueError("牌组 idx 必须按顺序从零连续递增")


def create_dealset(seed: str, count: int) -> DealSet:
    """用 Q-008 冻结的单一 Random(seed) 流生成牌组集。

    Args:
        seed: 原样保存的字符串主种子。
        count: 要生成的牌组数量，至少为 1。

    Returns:
        三手各 17 张、底牌独立且每个 ID 数组升序的牌组集。

    Raises:
        ValueError: seed 不是字符串，或 count 不是正整数（含布尔值）。
    """
    if not isinstance(seed, str):
        raise ValueError("主种子必须是字符串")
    if type(count) is not int or count < 1:
        raise ValueError("牌组数量必须是正整数")
    rng = random.Random(seed)  # noqa: S311  确定性比赛发牌，非密码学用途（Q-008/Q-009）
    return DealSet(seed, tuple(_create_deal(rng, idx) for idx in range(count)))


def canonical_bytes(ds: DealSet) -> bytes:
    """按 Q-008 输出 schema1 的规范 JSON 字节，无末尾换行。

    Args:
        ds: 已校验的不可变牌组集；每个具体牌 ID 数组按升序序列化。

    Returns:
        键排序、无空白分隔、保留 Unicode 的 UTF-8 JSON 字节。
        内容不含自身哈希、时间戳或需求外字段。
    """
    payload = {
        "version": _VERSION,
        "seed": ds.seed,
        "count": len(ds.deals),
        "deals": [_deal_payload(deal) for deal in ds.deals],
    }
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def dealset_id(ds: DealSet) -> str:
    """计算规范内容的 SHA-256 小写十六进制 ID（FR-TOUR-01）。

    Args:
        ds: 要标识的牌组集。

    Returns:
        64 字符内容 ID；单副 deal_id 按 Q-008 使用 f"{dealset_id}:{idx}"。
    """
    return hashlib.sha256(canonical_bytes(ds)).hexdigest()


def load_dealset(path: str | Path) -> DealSet:
    """从内容寻址文件加载并校验 schema1、守恒、规范字节与文件名哈希。

    Args:
        path: <sha256>.json 文件路径。

    Returns:
        可重新序列化为原文件字节的不可变牌组集。

    Raises:
        ValueError: JSON、字段、分配、规范字节或文件名哈希不合法。
        OSError: 文件无法读取。
    """
    source = Path(path)
    content = source.read_bytes()
    payload: object = json.loads(content)
    ds = _parse_dealset(payload)
    if content != canonical_bytes(ds):
        raise ValueError("牌组集文件必须是 schema1 规范 JSON 字节")
    if source.name != f"{dealset_id(ds)}.json":
        raise ValueError("牌组集文件名与内容 SHA-256 不符")
    return ds


def _validate_cards(cards: tuple[CardId, ...], size: int) -> None:
    if not isinstance(cards, tuple) or len(cards) != size:
        raise ValueError(f"牌 ID 数组必须是长度 {size} 的元组")
    if any(type(card) is not int or not 0 <= card < DECK_SIZE for card in cards):
        raise ValueError("具体牌 ID 必须是 0–53 的整数（不含布尔值）")


def _create_deal(rng: random.Random, idx: int) -> Deal:
    # Q-008：每副重新建立有序全牌，连续消费同一 RNG，不能按 idx 重新播种。
    deck = [CardId(card) for card in range(DECK_SIZE)]
    rng.shuffle(deck)
    hands = tuple(
        tuple(sorted(deck[start : start + _HAND_SIZE]))
        for start in range(0, _DEALT_COUNT, _HAND_SIZE)
    )
    return Deal(idx, hands, tuple(sorted(deck[_DEALT_COUNT:])), _LANDLORD_SEAT)


def _deal_payload(deal: Deal) -> dict[str, object]:
    return {
        "idx": deal.idx,
        "hands": [sorted(hand) for hand in deal.hands],
        "bottom": sorted(deal.bottom),
        "landlord_seat": deal.landlord_seat,
    }


def _schema_fields(value: object, expected: frozenset[str]) -> dict[str, object]:
    if not isinstance(value, dict) or value.keys() != expected:
        raise ValueError("牌组集 JSON 字段不符合 schema1")
    return value


def _read_integer(value: object) -> int:
    if type(value) is not int:
        raise ValueError("牌组集整数字段不接受布尔值或其他类型")
    return value


def _read_array(value: object) -> list[object]:
    if not isinstance(value, list):
        raise ValueError("牌组集数组字段必须是 JSON 数组")
    return value


def _read_cards(value: object) -> tuple[CardId, ...]:
    return tuple(CardId(_read_integer(card)) for card in _read_array(value))


def _parse_deal(payload: object) -> Deal:
    fields = _schema_fields(payload, _DEAL_FIELDS)
    hands = tuple(_read_cards(hand) for hand in _read_array(fields["hands"]))
    return Deal(
        _read_integer(fields["idx"]),
        hands,
        _read_cards(fields["bottom"]),
        _read_integer(fields["landlord_seat"]),
    )


def _parse_dealset(payload: object) -> DealSet:
    fields = _schema_fields(payload, _DEALSET_FIELDS)
    if _read_integer(fields["version"]) != _VERSION:
        raise ValueError("不支持的牌组集版本")
    seed = fields["seed"]
    if not isinstance(seed, str):
        raise ValueError("主种子必须是字符串")
    deals = tuple(_parse_deal(deal) for deal in _read_array(fields["deals"]))
    ds = DealSet(seed, deals)
    if _read_integer(fields["count"]) != len(deals):
        raise ValueError("count 与实际牌组数量不符")
    return ds
