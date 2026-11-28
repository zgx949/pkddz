"""P2-2：逐候选与重新执行的官方原始集合及 detector/selector 证据对照。"""

import json

from oracle.adapter import Position, counts, recheck


def verified_official(
    position: Position, claimed: dict, candidates: set, *, defect_probe: bool = False
) -> dict:
    """返回重执行且与声明一致的候选；矛盾证据绝不进入解释器。"""
    if not candidates:
        return {"raw": [], "generated": [], "previous": []}
    fresh = recheck(position, candidates, defect_probe=defect_probe)
    if not _same_previous(position, claimed, fresh):
        return {"raw": fresh["raw"], "generated": [], "previous": []}
    claimed_actions = _provenance(claimed)
    generated = [
        item
        for item in fresh["generated"]
        if _authentic(item, claimed_actions, claimed, fresh)
    ]
    result = {
        "raw": fresh["raw"],
        "generated": generated,
        "previous": fresh["previous"],
    }
    if defect_probe:
        result.update(detector=fresh["detector"], ud001=fresh["ud001"])
    return result


def _same_previous(position: Position, claimed: dict, fresh: dict) -> bool:
    action = counts(position.previous)
    original = {counts(cards): variants for cards, variants in claimed["previous"]}
    verified = {counts(cards): variants for cards, variants in fresh["previous"]}
    return _variants(original.get(action, [])) == _variants(verified.get(action, []))


def _provenance(result: dict) -> dict:
    return {counts(cards): variants for cards, variants in result["generated"]}


def _authentic(item, claimed_actions, claimed, fresh) -> bool:
    cards, variants = item
    action = counts(cards)
    # 分解、family/length、真实 selector 判定及 raw 成员资格必须逐候选相同。
    return _variants(variants) == _variants(
        claimed_actions.get(action, [])
    ) and _in_raw(action, claimed) == _in_raw(action, fresh)


def _variants(variants: list) -> set[str]:
    # 官方物理组合可能重复同一点数分解；只忽略完全相同的重复项。
    return {json.dumps(variant, sort_keys=True) for variant in variants}


def _in_raw(action: tuple[int, ...], result: dict) -> bool:
    return any(counts(cards) == action for cards in result["raw"])
