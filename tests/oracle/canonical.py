"""Q-011：逐项证明官方具体分解与 Q-004 唯一规范解释造成应手差异。"""

from collections import Counter
from dataclasses import dataclass

from oracle.adapter import ENV_RANKS, Position, counts
from oracle.verification import verified_official
from pkddz.core import Move, PatternKind, RulesConfig, can_beat, classify, to_text

PLANE_KINDS = {
    10: PatternKind.PLANE,
    11: PatternKind.PLANE_WITH_SINGLES,
    12: PatternKind.PLANE_WITH_PAIRS,
}
PLANE_PRIORITY = dict(zip(PLANE_KINDS.values(), range(3), strict=True))


@dataclass(frozen=True)
class Interpretation:
    """保存独立验证过的官方生成器具体分解及原始 selector 判定。"""

    move: Move
    body: tuple[int, ...]
    wings: tuple[int, ...]
    accepted: bool


def canonical_differences(position: Position, official: dict, extra: set) -> dict:
    """只解释原始官方额外动作；没有严格证据时仍留给差分测试失败。"""
    if not position.previous or not extra:
        return {}
    official = verified_official(position, official, extra)
    provenance = {
        counts(action): variants for action, variants in official["generated"]
    }
    previous = _verified_previous(position, official)
    proofs = {}
    for action in extra:
        proof = _prove_difference(
            position, action, provenance.get(action, []), previous
        )
        if proof is not None:
            proofs[to_text(action)] = proof
    return proofs


def _prove_difference(position, action, variants, previous):
    if previous is None or not physically_available(position, action):
        return None
    alternatives = interpretations(action, variants)
    preferred = _canonical_interpretation(action, alternatives)
    # 从官方生成器的独立分解核对 Q-004 次序，不用 legal_moves 自证。
    if preferred is None or can_beat(preferred.move, previous):
        return None
    alternatives = [
        item for item in alternatives if _changes_acceptance(item, preferred, previous)
    ]
    if not alternatives:
        return None
    return _evidence(min(alternatives, key=_priority), preferred, previous)


def _canonical_interpretation(action, alternatives) -> Interpretation | None:
    if not alternatives:
        return None
    preferred = min(alternatives, key=_priority)
    if classify(action, RulesConfig()) != preferred.move:
        return None
    return preferred


def physically_available(position: Position, action: tuple[int, ...]) -> bool:
    """独立验证动作属于手牌，且手牌与已出上手在同一副牌中可共存。"""
    hand = counts(position.hand)
    combined = counts((*position.hand, *position.previous))
    capacities = (*([4] * 13), 1, 1)
    return (
        0 < sum(action) <= 20
        and 1 <= len(position.hand) <= 20
        and len(position.previous) <= 20
        and all(0 <= used <= held for used, held in zip(action, hand, strict=True))
        and all(used <= cap for used, cap in zip(combined, capacities, strict=True))
    )


def interpretations(
    action: tuple[int, ...], variants: list, *, allow_bomb_wings: bool = False
) -> list[Interpretation]:
    """逐个复算上游飞机分解的物理组成、连续主体和翅膀规则。"""
    found = [
        _interpretation(action, variant, allow_bomb_wings=allow_bomb_wings)
        for variant in variants
    ]
    return [item for item in found if item is not None]


def _interpretation(
    action: tuple[int, ...], variant: list, *, allow_bomb_wings: bool
) -> Interpretation | None:
    if variant[0] not in PLANE_KINDS or len(variant) != 5:
        return None
    family, main, length, _, proof = variant
    body, wings = tuple(proof["body"]), tuple(proof["wings"])
    if counts(proof["cards"]) != action or counts((*body, *wings)) != action:
        return None
    if not _valid_body(body, main, length) or not _valid_wings(
        family, body, wings, allow_bomb_wings=allow_bomb_wings
    ):
        return None
    move = Move(PLANE_KINDS[family], ENV_RANKS.index(main), length, action)
    return Interpretation(move, body, wings, proof["accepted"] is True)


def _valid_body(body: tuple[int, ...], main: int, length: int) -> bool:
    ranks = Counter(body)
    if not ranks or set(ranks.values()) != {3}:
        return False
    return (
        len(ranks) == length >= 2
        and min(ranks) >= 3
        and max(ranks) == main <= 14
        and max(ranks) - min(ranks) + 1 == length
    )


def _valid_wings(
    family: int,
    body: tuple[int, ...],
    wings: tuple[int, ...],
    *,
    allow_bomb_wings: bool,
) -> bool:
    if set(body) & set(wings):
        return False
    length = len(body) // 3
    if family == 10:
        return not wings
    if family == 11:
        return len(wings) == length and (
            allow_bomb_wings or max(Counter(wings).values(), default=0) <= 3
        )
    # 默认禁止王炸作对子；Q-005 多组对子异点，不拆四张。
    return len(wings) == length * 2 and set(Counter(wings).values()) == {2}


def _verified_previous(position: Position, official: dict) -> Move | None:
    cards = counts(position.previous)
    previous = classify(cards, RulesConfig())
    provenance = {counts(action): variants for action, variants in official["previous"]}
    candidates = interpretations(cards, provenance.get(cards, []))
    if not candidates or previous != min(candidates, key=_priority).move:
        return None
    return previous


def _priority(item: Interpretation) -> tuple[int, int, int]:
    move = item.move
    return PLANE_PRIORITY[move.kind], -move.length, -move.main_rank


def _changes_acceptance(item, preferred, previous) -> bool:
    return (
        item.accepted
        and not preferred.accepted
        and _priority(preferred) < _priority(item)
        and can_beat(item.move, previous)
    )


def _evidence(alternative, canonical, previous) -> dict:
    return {
        "reason": "q004_canonical_priority",
        "action": canonical.move.text,
        "upstream": _interpretation_evidence(alternative),
        "canonical": _interpretation_evidence(canonical),
        "previous": {
            "kind": previous.kind,
            "main_rank": previous.main_rank,
            "length": previous.length,
            "text": previous.text,
        },
        "physical_subset": True,
        "can_beat_alternative": True,
        "can_beat_canonical": False,
    }


def _interpretation_evidence(item: Interpretation) -> dict:
    return {
        "kind": item.move.kind,
        "main_rank": item.move.main_rank,
        "length": item.move.length,
        "body": to_text(counts(item.body)),
        "wings": to_text(counts(item.wings)),
        "upstream_accepted": item.accepted,
    }
