"""逐项验证 FR-RULE-03 炸弹单翅膀配置差异，保留完整证明。"""

from collections import Counter

from oracle.adapter import Position, counts
from oracle.canonical import interpretations, physically_available
from oracle.verification import verified_official
from pkddz.core import RulesConfig, can_beat, classify, to_text


def configuration_differences(position: Position, official: dict, extra: set) -> dict:
    """仅解释所有官方分解都需要开启炸弹单翅膀开关的额外动作。"""
    if not extra:
        return {}
    official = verified_official(position, official, extra)
    provenance = {
        counts(action): variants for action, variants in official["generated"]
    }
    proofs = {}
    for action in extra:
        proof = _proof(position, action, provenance.get(action, []))
        if proof is not None:
            proofs[to_text(action)] = proof
    return proofs


def _proof(position: Position, action: tuple[int, ...], variants: list) -> dict | None:
    if not variants or not physically_available(position, action):
        return None
    parts = _bomb_wing_interpretations(action, variants)
    enabled = _switch_enables(action)
    if not parts or enabled is None:
        return None
    if not _legal_response(position, enabled) or not any(
        item.accepted for item in parts
    ):
        return None
    return {
        "reason": "plane_wings_allow_bomb_cards",
        "action": to_text(action),
        "default": False,
        "upstream": True,
        "physical_subset": True,
        "decompositions": [_part_evidence(item) for item in parts],
    }


def _bomb_wing_interpretations(action, variants) -> list:
    if not all(variant[0] == 11 and variant[3] for variant in variants):
        return []
    parts = interpretations(action, variants, allow_bomb_wings=True)
    if len(parts) != len(variants) or not all(_is_bomb_wing(item) for item in parts):
        return []
    return parts


def _switch_enables(action):
    if classify(action, RulesConfig()) is not None:
        return None
    return classify(action, RulesConfig(plane_wings_allow_bomb_cards=True))


def _is_bomb_wing(item) -> bool:
    return 4 in Counter(item.wings).values()


def _legal_response(position: Position, enabled) -> bool:
    if not position.previous:
        return True
    previous = classify(counts(position.previous), RulesConfig())
    return previous is not None and can_beat(enabled, previous)


def _part_evidence(item) -> dict:
    return {
        "body": to_text(counts(item.body)),
        "wings": to_text(counts(item.wings)),
        "upstream_accepted": item.accepted,
    }
