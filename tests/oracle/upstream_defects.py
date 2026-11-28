"""主人限定 UD-001：原始接受、全部合法分解不可压、三张翅膀剔除后翻转。"""

from collections import Counter
from dataclasses import dataclass
from itertools import chain

from oracle.adapter import ENV_RANKS, Position, counts
from oracle.canonical import PLANE_PRIORITY, interpretations, physically_available
from oracle.decompositions import SEARCHED_BODY_RANGES, plane_decompositions
from oracle.snapshot import UPSTREAM_COMMIT
from oracle.verification import verified_official
from pkddz.core import Move, PatternKind, RulesConfig, can_beat, classify, to_text


@dataclass(frozen=True)
class Context:
    """保存独立重查结果及穷举确认的上手，不接受声明中的诊断布尔。"""

    native: dict
    previous: Move
    previous_parts: list


def upstream_differences(position: Position, official: dict, extra: set) -> dict:
    """仅按 UD-001 机制分类；没有全部证据的候选保持 unexplained。"""
    if not extra or not position.previous:
        return {}
    native = verified_official(position, official, extra, defect_probe=True)
    context = _context(position, native)
    if context is None:
        return {}
    provenance = {counts(action): variants for action, variants in native["generated"]}
    proofs = {}
    for action in extra:
        proof = _prove(position, action, provenance.get(action, []), context)
        if proof is not None:
            proofs[to_text(action)] = proof
    return proofs


def _context(position: Position, native: dict) -> Context | None:
    cards = counts(position.previous)
    parts = plane_decompositions(cards)
    previous = classify(cards, RulesConfig())
    if not _canonical_matches(cards, parts) or previous is None:
        return None
    if not _native_previous_matches(native.get("detector", {}), previous):
        return None
    return Context(native, previous, parts)


def _native_previous_matches(detector: dict, previous: Move) -> bool:
    return (
        previous.kind == PatternKind.PLANE_WITH_SINGLES
        and detector.get("type") == 11
        and detector.get("len") == previous.length
        and detector.get("rank") == ENV_RANKS[previous.main_rank - previous.length + 1]
    )


def _prove(position, action, variants, context) -> dict | None:
    if not variants or not physically_available(position, action):
        return None
    parts = plane_decompositions(action)
    if not _canonical_matches(action, parts) or _any_beating(
        parts, context.previous_parts
    ):
        return None
    accepted = interpretations(action, variants)
    probes = _mechanisms(position, parts, accepted, context.native)
    if not probes or not _in_raw(action, context.native):
        return None
    return _evidence(action, parts, probes, context)


def _canonical_matches(cards, parts) -> bool:
    if not parts:
        return False
    preferred = min(parts, key=_priority).move
    return classify(cards, RulesConfig()) == preferred


def _priority(part) -> tuple:
    move = part.move
    return PLANE_PRIORITY[move.kind], -move.length, -move.main_rank


def _any_beating(parts, previous_parts) -> bool:
    return any(_beats_any_previous(part.move, previous_parts) for part in parts)


def _beats_any_previous(move: Move, previous_parts: list) -> bool:
    return any(_beats_or_conflicts(move, previous.move) for previous in previous_parts)


def _rank_rule(move: Move, previous: Move) -> bool:
    return (
        move.kind == previous.kind
        and move.length == previous.length
        and move.main_rank > previous.main_rank
    )


def _beats_or_conflicts(move: Move, previous: Move) -> bool:
    expected = _rank_rule(move, previous)
    return expected or can_beat(move, previous) != expected


def _mechanisms(position, parts, accepted, native) -> list:
    groups = [_part_mechanisms(position, part, accepted, native) for part in parts]
    return list(chain.from_iterable(groups))


def _part_mechanisms(position, part, accepted, native) -> list:
    if not _native_allowed(part, accepted):
        return []
    return [
        probe for probe in native.get("ud001", []) if _mechanism(position, part, probe)
    ]


def _native_allowed(part, accepted) -> bool:
    return part.move.kind == PatternKind.PLANE_WITH_SINGLES and any(
        item.accepted and item.move == part.move for item in accepted
    )


def _mechanism(position, part, probe) -> bool:
    return (
        _same_probe(part, probe)
        and _wrong_wing(part, probe)
        and _native_flip(position, probe)
    )


def _same_probe(part, probe) -> bool:
    return (
        counts(probe["cards"]) == part.move.cards
        and counts(probe["body"]) == counts(part.body)
        and counts(probe["wings"]) == counts(part.wings)
    )


def _wrong_wing(part, probe) -> bool:
    wrong = probe["wrong_rank"]
    return (
        Counter(part.wings)[wrong] == 3
        and wrong not in part.body
        and wrong == _triple_max((*part.body, *part.wings))
        and wrong > max(part.body)
    )


def _native_flip(position, probe) -> bool:
    return (
        probe["with_wing"] is True
        and probe["without_wing"] is False
        and probe["previous_rank"] == _triple_max(position.previous)
        and probe["wrong_rank"] > probe["previous_rank"]
    )


def _triple_max(cards) -> int:
    return max(rank for rank, count in Counter(cards).items() if count == 3)


def _in_raw(action, native) -> bool:
    return any(counts(cards) == action for cards in native["raw"])


def _evidence(action, parts, probes, context) -> dict:
    return {
        "reason": "UPSTREAM_DEFECT",
        "defect_id": "UD-001",
        "upstream_commit": UPSTREAM_COMMIT,
        "source": "douzero/env/move_selector.py:filter_type_11_serial_3_1",
        "action": to_text(action),
        "raw_reexecuted": True,
        "searched_body_ranges_per_action": SEARCHED_BODY_RANGES,
        "legal_decomposition_count": len(parts),
        "previous_decomposition_count": len(context.previous_parts),
        "decompositions": [
            _part_evidence(part, context.previous_parts) for part in parts
        ],
        "previous_decompositions": [
            _description(part) for part in context.previous_parts
        ],
        "all_legal_decompositions_nonbeating": True,
        "native_counterfactuals": probes,
    }


def _description(part) -> dict:
    move = part.move
    return {
        "kind": move.kind,
        "main_rank": move.main_rank,
        "length": move.length,
        "body": to_text(counts(part.body)),
        "wings": to_text(counts(part.wings)),
    }


def _part_evidence(part, previous_parts) -> dict:
    return {
        **_description(part),
        "comparisons": [
            _comparison(part.move, previous) for previous in previous_parts
        ],
    }


def _comparison(move, previous) -> dict:
    return {
        "previous_body": to_text(counts(previous.body)),
        "can_beat": can_beat(move, previous.move),
        "rank_rule_can_beat": _rank_rule(move, previous.move),
    }
