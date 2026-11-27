"""核对冻结规则配置的字段、默认值和不可变性。"""

from dataclasses import FrozenInstanceError, asdict, replace

import pytest

from pkddz.core import RulesConfig


def test_defaults_match_frozen_rule_configuration() -> None:
    assert asdict(RulesConfig()) == {
        "version": "r1",
        "kicker_same_rank_as_main": False,
        "plane_wings_allow_bomb_cards": False,
        "allow_four_with_two": True,
        "allow_rocket_as_pair_kicker": False,
    }


@pytest.mark.parametrize(
    "field",
    [
        "kicker_same_rank_as_main",
        "plane_wings_allow_bomb_cards",
        "allow_four_with_two",
        "allow_rocket_as_pair_kicker",
    ],
)
def test_switches_are_independent_and_immutable(field: str) -> None:
    original = RulesConfig()
    expected = asdict(original)
    expected[field] = not expected[field]
    changed = replace(original, **{field: expected[field]})
    assert asdict(changed) == expected
    assert original == RulesConfig()
    with pytest.raises(FrozenInstanceError):
        setattr(original, field, expected[field])
