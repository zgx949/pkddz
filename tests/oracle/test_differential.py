"""FR-RULE-11 / AC-03：真实官方实现与默认规则的集合差分。"""

import json
from collections import Counter

import pytest

from oracle.adapter import Position, counts, evaluate
from oracle.audit import compare_position, coverage
from oracle.boundaries import boundary_positions
from oracle.samples import RANDOM_POSITIONS, SEED, cards, random_positions

pytestmark = pytest.mark.oracle


def _assert_physical(position):
    total = counts((*position.hand, *position.previous))
    assert all(count <= 4 for count in total[:13]), position
    assert all(count <= 1 for count in total[13:]), position
    assert 1 <= len(position.hand) <= 20


@pytest.mark.parametrize("position", boundary_positions(), ids=str)
def test_boundary_is_physical(position):
    _assert_physical(position)


def test_ten_thousand_seeded_positions_and_boundaries(tmp_path):
    random_cases = random_positions()
    assert len(random_cases) == RANDOM_POSITIONS
    assert random_cases == random_positions()
    positions = [*random_cases, *boundary_positions()]
    for position in positions:
        _assert_physical(position)
    official = evaluate(positions)
    assert len(official) == len(positions)
    comparisons = [
        compare_position(pos, result)
        for pos, result in zip(positions, official, strict=True)
    ]
    report = _report(positions, official, comparisons)
    artifact = tmp_path / "differences.json"
    artifact.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    assert report["coverage"]["lead"] >= 5000
    assert report["coverage"]["response"] >= 5000
    assert set(report["coverage"]["generated_families"]) == set(range(1, 15))
    assert report["action_totals"]["configuration"] == 2
    assert report["action_totals"]["canonical"] == 1
    assert report["action_totals"].get("upstream_defect", 0) == 0
    assert not report["unexplained"], f"{artifact}: {report['unexplained'][:3]}"


def test_additional_selector_case_is_counted_separately():
    position = Position(cards("666777888AAA"), cards("333999TTTJJJ"))
    audit = compare_position(position, evaluate([position])[0])
    totals = _action_totals([audit])
    assert totals == {
        "actual": 1,
        "oracle": 2,
        "configuration": 0,
        "canonical": 0,
        "upstream_defect": 1,
        "unexplained": 0,
    }


def _report(positions, official, comparisons):
    differences = [
        item for item in comparisons if item["oracle_only"] or item["project_only"]
    ]
    unexplained = [item for item in differences if item["unexplained"]]
    return {
        "seed": SEED,
        "random_positions": RANDOM_POSITIONS,
        "coverage": coverage(positions, official),
        "action_totals": dict(_action_totals(comparisons)),
        "difference_positions": len(differences),
        "differences": sorted(differences, key=_minimal_order),
        "unexplained": sorted(unexplained, key=_minimal_order),
    }


def _minimal_order(item):
    return len(item["hand"]) + len(item["previous"]), item["hand"], item["previous"]


def _action_totals(comparisons):
    total = Counter()
    for item in comparisons:
        if item.get("upstream_defect"):
            total["upstream_defect"] += len(item["upstream_defect"])
        total.update(
            {
                "actual": item["actual_actions"],
                "oracle": item["oracle_actions"],
                "configuration": len(item["configuration"]),
                "canonical": len(item["canonical"]),
                "unexplained": len(item["unexplained"]),
            }
        )
    return total
