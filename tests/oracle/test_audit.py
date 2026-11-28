"""差分分类不能吞掉新增动作、缺失动作或已知 Q-004 反例。"""

import copy
import json
from pathlib import Path

import pytest

from oracle.adapter import Position, counts, evaluate
from oracle.audit import audit_actions, compare_position
from oracle.samples import cards

pytestmark = pytest.mark.oracle


@pytest.fixture(scope="module")
def simple_official():
    return evaluate([Position(cards("4"))])[0]


def test_unknown_oracle_action_is_not_hidden(simple_official):
    changed = copy.deepcopy(simple_official)
    changed["raw"].append(list(cards("3")))
    result = compare_position(Position(cards("4")), changed)
    assert result["unexplained"] == ["3"]


def test_missing_oracle_action_is_not_hidden(simple_official):
    changed = copy.deepcopy(simple_official)
    changed["raw"] = []
    result = compare_position(Position(cards("4")), changed)
    assert result["unexplained"] == ["4"]


def test_configuration_explanation_requires_every_decomposition():
    position = Position(cards("3334445556662222"))
    official = evaluate([position])[0]
    assert compare_position(position, official)["configuration"] == ["3334445556662222"]
    changed = copy.deepcopy(official)
    variants = _variants(changed, position.hand)
    variants.append([11, 6, 4, False])
    assert compare_position(position, changed)["unexplained"] == ["3334445556662222"]


def _variants(official, hand):
    for action, variants in official["generated"]:
        if tuple(action) == hand:
            return variants
    raise AssertionError("Official action missing from provenance")


@pytest.fixture(scope="module")
def q004_case():
    fixture = json.loads(
        (Path(__file__).parent / "fixtures" / "q004-bare-plane.json").read_text()
    )
    position = Position(cards(fixture["hand"]), cards(fixture["previous"]))
    return position, evaluate([position])[0]


def test_q004_counterexample_has_strict_decomposition_evidence(q004_case):
    position, official = q004_case
    result = compare_position(position, official)
    assert result["oracle_only"] == ["666777888999"]
    assert result["unexplained"] == []
    assert result["canonical"] == ["666777888999"]
    assert result["configuration"] == []
    evidence = result["evidence"][0]
    assert evidence["upstream"]["body"] == "777888999"
    assert evidence["upstream"]["wings"] == "666"
    assert evidence["upstream"]["upstream_accepted"] is True
    assert evidence["canonical"]["body"] == "666777888999"
    assert evidence["canonical"]["upstream_accepted"] is False
    assert evidence["can_beat_alternative"] is True
    assert evidence["can_beat_canonical"] is False


@pytest.mark.parametrize("hand", ["777888999TTT", "888999TTTJJJ", "999TTTJJJQQQ"])
def test_q004_proof_is_not_a_sample_whitelist(hand):
    position = Position(cards(hand), cards("333444555678"))
    result = compare_position(position, evaluate([position])[0])
    assert result["canonical"] == [hand]
    assert result["unexplained"] == []


@pytest.mark.parametrize(
    "damage", ["body", "cards", "decision", "previous", "physical"]
)
def test_invalid_q004_evidence_stays_unexplained(q004_case, damage):
    position, official = q004_case
    changed = copy.deepcopy(official)
    if damage == "physical":
        position = Position((*position.hand, 6), position.previous)
    else:
        _damage_evidence(changed, position.hand, damage)
    result = audit_actions(position, changed, {counts(())})
    assert "666777888999" in result["unexplained"]
    assert result["canonical"] == []


def _damage_evidence(official, hand, damage):
    if damage == "previous":
        official["previous"] = []
        return
    for variant in _variants(official, hand):
        _damage_variant(variant, damage)


def _damage_variant(variant, damage):
    if damage == "body":
        variant[4]["body"] = [6]
    elif damage == "cards":
        variant[4]["cards"] = [6]
    else:
        variant[4]["accepted"] = False


def test_q004_does_not_hide_an_added_unrelated_action(q004_case):
    position, official = q004_case
    changed = copy.deepcopy(official)
    changed["raw"].append(list(cards("2")))
    result = compare_position(position, changed)
    assert result["canonical"] == ["666777888999"]
    assert result["unexplained"] == ["2"]


def test_wrong_project_rejection_of_a_plane_still_fails():
    position = Position(cards("666777"), cards("333444"))
    official = evaluate([position])[0]
    result = audit_actions(position, official, {counts(())})
    assert result["unexplained"] == ["666777"]
    assert result["canonical"] == []


def test_wrong_project_acceptance_still_fails(q004_case):
    position, official = q004_case
    result = audit_actions(position, official, {counts(()), counts(cards("6"))})
    assert result["canonical"] == ["666777888999"]
    assert result["unexplained"] == ["6"]


def test_unknown_numeric_rank_is_rejected():
    with pytest.raises(ValueError, match="Unknown DouZero rank"):
        counts([99])
