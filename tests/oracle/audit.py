"""比较原始官方集合，逐项记录配置及 Q-011 规范归类的严格证明。"""

from collections import Counter
from itertools import chain

from oracle.adapter import Position, counts
from oracle.canonical import canonical_differences
from oracle.configuration import configuration_differences
from oracle.upstream_defects import upstream_differences
from pkddz.core import RulesConfig, classify, legal_moves, to_text

DEFAULT = RulesConfig()


def compare_position(position: Position, official: dict) -> dict:
    """返回原始集合差异；不修改 oracle 输出或过滤局面。"""
    previous = None
    if position.previous:
        previous = classify(counts(position.previous), DEFAULT)
        assert previous is not None, position
    actual = {
        move.cards for move in legal_moves(counts(position.hand), previous, DEFAULT)
    }
    return audit_actions(position, official, actual)


def audit_actions(position: Position, official: dict, actual: set) -> dict:
    """审计给定项目动作集合；此入口也用于注入错误集合的防吞回归。"""
    raw = {counts(action) for action in official["raw"]}
    configuration = configuration_differences(position, official, raw - actual)
    canonical = canonical_differences(position, official, raw - actual)
    remaining = {
        action
        for action in raw - actual
        if to_text(action) not in configuration and to_text(action) not in canonical
    }
    defects = upstream_differences(position, official, remaining)
    extra = {to_text(action) for action in raw - actual}
    unexplained = extra - configuration.keys() - canonical.keys() - defects.keys()
    unexplained.update(to_text(action) for action in actual - raw)
    result = {
        "hand": to_text(counts(position.hand)),
        "previous": to_text(counts(position.previous)),
        "oracle_only": sorted(to_text(action) for action in raw - actual),
        "project_only": sorted(to_text(action) for action in actual - raw),
        "configuration": sorted(configuration),
        "canonical": sorted(canonical),
        "evidence": [*configuration.values(), *canonical.values(), *defects.values()],
        "unexplained": sorted(unexplained),
        "actual_actions": len(actual),
        "oracle_actions": len(raw),
        "project_action_set": sorted(to_text(action) for action in actual),
        "oracle_action_set": sorted(to_text(action) for action in raw),
    }
    if defects:
        result["upstream_defect"] = sorted(defects)
    return result


def coverage(positions: list[Position], results: list[dict]) -> dict:
    """汇总真实输入/输出数量及官方生成器牌族，不使用项目自身作为期望。"""
    families = Counter()
    for result in results:
        families.update(_families(result))
    return {
        "positions": len(positions),
        "lead": sum(not position.previous for position in positions),
        "response": sum(bool(position.previous) for position in positions),
        "generated_families": dict(sorted(families.items())),
        "hand_sizes": dict(sorted(Counter(len(pos.hand) for pos in positions).items())),
    }


def _families(result: dict) -> set[int]:
    variants = chain.from_iterable(variants for _, variants in result["generated"])
    return {variant[0] for variant in variants}
