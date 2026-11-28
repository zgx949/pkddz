"""UD-001 机制正例及三类必需防吞负例，不使用样本白名单。"""

import copy

import pytest

from oracle.adapter import Position, counts, evaluate, recheck
from oracle.audit import compare_position
from oracle.decompositions import plane_decompositions
from oracle.samples import cards
from oracle.upstream_defects import upstream_differences
from pkddz.core import PatternKind, RulesConfig, can_beat, classify

pytestmark = pytest.mark.oracle


@pytest.mark.parametrize(
    "hand, previous",
    [
        ("555666777AAA", "333888999TTT"),
        ("444555666KKK", "333999TTTJJJ"),
        ("333444555666AAA2", "777888999TTTJQKA"),
    ],
)
def test_ud001_is_a_mechanism_across_ranks_and_lengths(hand, previous):
    position = Position(cards(hand), cards(previous))
    audit = compare_position(position, evaluate([position])[0])
    assert audit["upstream_defect"] == [hand]
    assert audit["canonical"] == audit["configuration"] == audit["unexplained"] == []
    proof = audit["evidence"][0]
    assert proof["defect_id"] == "UD-001"
    assert proof["all_legal_decompositions_nonbeating"] is True


def test_larger_real_body_is_legal_and_matches_official():
    position = Position(cards("999TTTJJJAAA"), cards("333666777888"))
    official = evaluate([position])[0]
    audit = compare_position(position, official)
    assert (
        audit["oracle_action_set"]
        == audit["project_action_set"]
        == ["999TTTJJJAAA", "PASS"]
    )
    assert audit["unexplained"] == audit.get("upstream_defect", []) == []
    assert upstream_differences(position, official, {counts(position.hand)}) == {}


def test_alternative_larger_legal_body_cannot_be_ud001():
    position = Position(cards("666777888999"), cards("333444555678"))
    official = evaluate([position])[0]
    parts = plane_decompositions(counts(position.hand))
    previous = classify(counts(position.previous), RulesConfig())
    assert previous is not None
    singles = [
        part for part in parts if part.move.kind == PatternKind.PLANE_WITH_SINGLES
    ]
    assert {part.body for part in singles} == {cards("666777888"), cards("777888999")}
    assert any(can_beat(part.move, previous) for part in singles)
    audit = compare_position(position, official)
    assert audit["canonical"] == ["666777888999"]
    assert audit.get("upstream_defect", []) == audit["unexplained"] == []
    assert upstream_differences(position, official, {counts(position.hand)}) == {}


def test_forged_false_to_true_raw_and_probe_are_rejected():
    position = Position(cards("666777888AAA"), cards("999TTTJJJ222"))
    original = evaluate([position])[0]
    assert list(position.hand) not in original["raw"]
    forged = copy.deepcopy(original)
    variants = _full_variants(forged, position.hand)
    _forge_decisions(variants)
    forged["raw"].append(list(position.hand))
    forged["ud001"] = [{"with_wing": True, "without_wing": False}]
    assert upstream_differences(position, forged, {counts(position.hand)}) == {}
    audit = compare_position(position, forged)
    assert audit["unexplained"] == ["666777888AAA"]
    assert audit.get("upstream_defect", []) == []


def _full_variants(official, hand):
    groups = {tuple(action): variants for action, variants in official["generated"]}
    return groups[hand]


def _forge_decisions(variants):
    for variant in variants:
        assert variant[4]["accepted"] is False
        variant[4]["accepted"] = True


def test_ud001_rejects_tampered_decomposition_in_a_real_accepted_case():
    position = Position(cards("666777888AAA"), cards("333999TTTJJJ"))
    forged = evaluate([position])[0]
    _full_variants(forged, position.hand)[0][4]["body"] = list(cards("777888AAA"))
    audit = compare_position(position, forged)
    assert audit["unexplained"] == ["666777888AAA"]
    assert audit.get("upstream_defect", []) == []


def test_native_wing_removal_is_reexecuted_not_read_from_claim():
    position = Position(cards("666777888AAA"), cards("333999TTTJJJ"))
    official = evaluate([position])[0]
    official["ud001"] = [{"with_wing": False, "without_wing": True}]
    fresh = recheck(position, {counts(position.hand)}, defect_probe=True)
    assert fresh["ud001"][0]["with_wing"] is True
    assert fresh["ud001"][0]["without_wing"] is False
    assert compare_position(position, official)["upstream_defect"] == ["666777888AAA"]


@pytest.mark.parametrize("previous", ["3", "33", "333"])
def test_non_plane_previous_with_forged_acceptance_stays_unknown(previous):
    position = Position(cards("666777888AAA"), cards(previous))
    forged = evaluate([position])[0]
    _forge_decisions(_full_variants(forged, position.hand))
    forged["raw"].append(list(position.hand))
    audit = compare_position(position, forged)
    assert audit.get("upstream_defect", []) == []
    assert audit["unexplained"] == ["666777888AAA"]


@pytest.mark.parametrize(
    "hand, expected",
    [
        ("33344455", 1),
        ("333444555666", 3),
        ("3334445556667778", 2),
        ("3334445556667777", 0),
        ("33334444", 0),
        ("3334445566", 1),
        ("AAA2223344", 0),
        ("33344455XD", 0),
        ("333444XD", 1),
    ],
)
def test_finite_search_includes_every_legal_plane_interpretation(hand, expected):
    parts = plane_decompositions(counts(cards(hand)))
    assert len(parts) == expected
