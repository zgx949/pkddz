"""P2-1：唯一合法飞机主体的上游 selector 差异，待架构师另行裁决。"""

from collections import Counter

import pytest

from oracle.adapter import Position, counts, evaluate, recheck
from oracle.audit import compare_position
from oracle.canonical import physically_available
from oracle.samples import cards
from pkddz.core import RulesConfig, can_beat, classify

pytestmark = pytest.mark.oracle


@pytest.fixture(scope="module")
def selector_case():
    position = Position(cards("666777888AAA"), cards("333999TTTJJJ"))
    official = evaluate([position])[0]
    return position, official, compare_position(position, official)


def _full_planes(result, hand):
    groups = {tuple(action): variants for action, variants in result}
    return [variant for variant in groups[hand] if variant[0] in (10, 11, 12)]


def test_selector_cause_has_unique_bodies_and_larger_wings(selector_case):
    position, official, audit = selector_case
    assert physically_available(position, counts(position.hand))
    own = _full_planes(official["generated"], position.hand)
    previous = _full_planes(official["previous"], position.previous)
    assert len(own) == len(previous) == 1
    assert own[0][4]["body"] == list(cards("666777888"))
    assert own[0][4]["wings"] == list(cards("AAA"))
    assert previous[0][4]["body"] == list(cards("999TTTJJJ"))
    assert previous[0][4]["wings"] == list(cards("333"))
    assert _selector_rank(position.hand) == 14
    assert _selector_rank(position.previous) == 11
    _assert_comparison(position)
    fresh = recheck(position, {counts(position.hand)})
    assert fresh["detector"] == {"type": 11, "rank": 9, "len": 3}
    assert fresh["raw"] == official["raw"]
    assert _full_planes(fresh["generated"], position.hand)[0][4]["accepted"] is True
    assert audit["oracle_action_set"] == ["666777888AAA", "PASS"]
    assert audit["project_action_set"] == ["PASS"]
    assert audit["canonical"] == audit["configuration"] == []
    assert audit["unexplained"] == ["666777888AAA"]


def _selector_rank(hand):
    return max(rank for rank, count in Counter(hand).items() if count == 3)


def _assert_comparison(position):
    move = classify(counts(position.hand), RulesConfig())
    previous = classify(counts(position.previous), RulesConfig())
    assert move is not None and previous is not None
    assert move.main_rank == 5 and previous.main_rank == 8
    assert move.length == previous.length == 3
    assert not can_beat(move, previous)


def test_real_selector_disagreement_requires_a_ruling(selector_case):
    _position, _official, audit = selector_case
    # 不做 xfail/跳过或新类别豁免；裁决前由正常 oracle 验收真实失败。
    assert not audit["unexplained"], audit
