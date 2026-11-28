"""P2-2：真实上游重查必须拒绝 False→True 与伪造 raw 的联合篡改。"""

import copy

import pytest

from oracle.adapter import Position, counts, evaluate, recheck
from oracle.audit import compare_position
from oracle.canonical import canonical_differences
from oracle.configuration import configuration_differences
from oracle.samples import cards

FORGED_CASES = (
    ("666777888999", "333444555TTT", "canonical", 11),
    ("777888999TTT2222", "333444555666KAAA", "configuration", 15),
)
pytestmark = pytest.mark.oracle


@pytest.mark.parametrize("hand, previous, category, native_type", FORGED_CASES)
@pytest.mark.parametrize("damage", ["joint", "raw_only", "decision_only"])
def test_forged_acceptance_and_raw_are_rejected(
    hand, previous, category, native_type, damage
):
    position = Position(cards(hand), cards(previous))
    original = evaluate([position])[0]
    assert list(position.hand) not in original["raw"]
    assert compare_position(position, original)["unexplained"] == []
    fresh = recheck(position, {counts(position.hand)})
    assert fresh["detector"]["type"] == native_type
    variants = _plane_variants(original, position.hand)
    assert variants and all(variant[4]["accepted"] is False for variant in variants)
    forged = _forge(original, position.hand, damage)
    extra = {counts(position.hand)}
    assert canonical_differences(position, forged, extra) == {}
    assert configuration_differences(position, forged, extra) == {}
    if damage != "decision_only":
        result = compare_position(position, forged)
        assert result[category] == []
        assert result["unexplained"] == [hand]


def _plane_variants(official, hand):
    groups = {tuple(action): variants for action, variants in official["generated"]}
    return [variant for variant in groups[hand] if variant[0] == 11]


def _forge(official, hand, damage):
    forged = copy.deepcopy(official)
    if damage != "raw_only":
        for variant in _plane_variants(forged, hand):
            variant[4]["accepted"] = True
    if damage != "decision_only":
        forged["raw"].append(list(hand))
    return forged


@pytest.mark.parametrize("field", ["family", "length", "body"])
def test_native_family_length_and_decomposition_are_rechecked(field):
    position = Position(cards("666777888999"), cards("333444555678"))
    original = evaluate([position])[0]
    forged = copy.deepcopy(original)
    variant = _plane_variants(forged, position.hand)[0]
    _damage_variant(variant, field)
    result = compare_position(position, forged)
    assert result["canonical"] == []
    assert result["unexplained"] == ["666777888999"]


def _damage_variant(variant, field):
    if field == "family":
        variant[0] = 10
    elif field == "length":
        variant[2] += 1
    else:
        variant[4]["body"] = [6]
