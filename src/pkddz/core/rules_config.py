"""core 层的规则配置：冻结接口 §6.3 中的地方规则开关。"""

from dataclasses import dataclass


@dataclass(frozen=True)
class RulesConfig:
    """保存 FR-RULE-03 的配置及版本，不执行 IO。

    Attributes:
        version: 规则版本，默认 r1。
        kicker_same_rank_as_main: 带牌能否与主牌同点，默认禁止。
        plane_wings_allow_bomb_cards: 飞机翅膀能否含同点四张，默认禁止。
        allow_four_with_two: 是否允许四带二单、四带二对，默认允许。
        allow_rocket_as_pair_kicker: 王炸能否充当对子带牌，默认禁止。
            Q-005：作用于三带二、飞机带对、四带二对。
    """

    version: str = "r1"
    kicker_same_rank_as_main: bool = False
    plane_wings_allow_bomb_cards: bool = False
    allow_four_with_two: bool = True
    allow_rocket_as_pair_kicker: bool = False
