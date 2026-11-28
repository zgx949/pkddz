"""core 层的纯压制判断：只回答已识别的牌型能否压过上家。"""

from pkddz.core.patterns import Move, PatternKind


def can_beat(move: Move, prev: Move) -> bool:
    """判断 move 能否压过上家 prev，规则见 FR-RULE-02。

    Args:
        move: 本家要出的合法牌型，不能是 PASS。
        prev: 上家出的合法牌型，不能是 PASS。

    Returns:
        能压过返回 True；同型同长比较主牌点数，带牌不参与比较。
        炸弹压普通牌型，王炸最大，任何牌型均不能压过自身。
    """
    if prev.kind == PatternKind.ROCKET:
        return False
    if move.kind == PatternKind.ROCKET:
        return True
    if move.kind == PatternKind.BOMB and prev.kind != PatternKind.BOMB:
        return True
    return (
        move.kind == prev.kind
        and move.length == prev.length
        and move.main_rank > prev.main_rank
    )
