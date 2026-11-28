"""core 层的纯计分：按 Q-006 分离正式积分与表演赛倍数。"""

from dataclasses import dataclass
from enum import StrEnum

_SEAT_COUNT = 3
_LANDLORD_WEIGHT = 2
_DOUBLING_FACTOR = 2
_ALLOWED_BASES = (1, 2, 3)


class Side(StrEnum):
    """表示冻结事件 winner_side 的地主或农民阵营。"""

    LANDLORD = "landlord"
    FARMERS = "farmers"


@dataclass(frozen=True)
class ShowFactors:
    """保存 Q-006 的表演赛因素，不统计出牌或判断春天触发条件。

    Attributes:
        bombs: 已打出的炸弹次数，必须非负。
        rockets: 已打出的王炸次数，必须非负。
        spring: 引擎已判定的春天，只能用于地主胜。
        anti_spring: 引擎已判定的反春，只能用于农民胜，与春天互斥。
    """

    bombs: int
    rockets: int
    spring: bool
    anti_spring: bool


def official_scores(winner_side: Side, landlord_seat: int) -> tuple[int, int, int]:
    """计算 FR-STAT-01 的正式分，供结束或判负事件使用。

    Args:
        winner_side: 获胜阵营；判负局由引擎按责任选手的阵营确定。
        landlord_seat: 地主座位，允许 0、1、2。

    Returns:
        按座位排列的正式积分；地主 ±2，农民各 ∓1，不含表演赛倍数。

    Raises:
        ValueError: 地主座位不在 0–2。
    """
    if not 0 <= landlord_seat < _SEAT_COUNT:
        raise ValueError("地主座位必须在 0–2")
    farmer_score = 1
    if winner_side == Side.LANDLORD:
        farmer_score = -1
    scores = [farmer_score] * _SEAT_COUNT
    scores[landlord_seat] = -_LANDLORD_WEIGHT * farmer_score
    return scores[0], scores[1], scores[2]


def show_multiplier(factors: ShowFactors) -> int:
    """按 FR-RULE-10 累乘每个炸弹、王炸和春天因素的两倍。

    Args:
        factors: 已统计的炸弹/王炸次数及已判定的春天/反春。

    Returns:
        无翻倍因素时为 1，否则每个因素各乘 2。

    Raises:
        ValueError: 炸弹或王炸次数为负，或春天与反春同时成立。
    """
    if factors.bombs < 0 or factors.rockets < 0:
        raise ValueError("炸弹和王炸次数必须非负")
    if factors.spring and factors.anti_spring:
        raise ValueError("春天与反春不能同时成立")
    doublings = (
        factors.bombs + factors.rockets + int(factors.spring) + int(factors.anti_spring)
    )
    return int(_DOUBLING_FACTOR**doublings)


def show_scores(
    winner_side: Side, landlord_seat: int, base: int, factors: ShowFactors
) -> tuple[int, int, int]:
    """计算 Q-006 的表演赛分，结果不写入正式积分事件或榜单。

    Args:
        winner_side: 获胜阵营。
        landlord_seat: 地主座位，允许 0、1、2。
        base: 叫分底分，只允许 1、2、3；本模块不实现叫分流程。
        factors: 炸弹/王炸计数与引擎已判定的春天/反春。

    Returns:
        按座位排列的表演赛积分，三家之和为零。

    Raises:
        ValueError: 座位、底分或因素无效，或春天/反春与胜方不符。
    """
    if base not in _ALLOWED_BASES:
        raise ValueError("表演赛底分只能为 1、2、3")
    if factors.spring and winner_side != Side.LANDLORD:
        raise ValueError("春天只能用于地主胜")
    if factors.anti_spring and winner_side != Side.FARMERS:
        raise ValueError("反春只能用于农民胜")
    scores = official_scores(winner_side, landlord_seat)
    unit = base * show_multiplier(factors)
    return scores[0] * unit, scores[1] * unit, scores[2] * unit
