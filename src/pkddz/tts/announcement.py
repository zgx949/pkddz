"""将既有动作文本变成系统报牌台词，不依赖规则引擎或事件模块。"""

from pkddz.tts.base import TTSError

RANK_NAMES = dict(
    zip(
        "3456789TJQKA2XD",
        (
            "三",
            "四",
            "五",
            "六",
            "七",
            "八",
            "九",
            "十",
            "J",
            "Q",
            "K",
            "A",
            "二",
            "小王",
            "大王",
        ),
        strict=True,
    )
)
ANNOUNCEMENTS = {
    "pass": "要不起",
    "bomb": "炸弹！",
    "rocket": "王炸！",
    "straight": "顺子",
    "pair_straight": "连对",
    "plane": "飞机！",
    "plane_with_singles": "飞机带单",
    "plane_with_pairs": "飞机带对",
    "triple_with_single": "三带一",
    "triple_with_pair": "三带二",
    "four_with_two_singles": "四带二",
    "four_with_two_pairs": "四带两对",
}
RANK_PREFIXES = {"single": "", "pair": "对", "triple": "三个"}


def speech_text(taunt: str | None, *, kind: str, text: str) -> str:
    """有台词时保留原文，无台词时按 05 的 kind/text 报牌。

    Args:
        taunt: 已由工具层处理的台词，None/空白表示无台词。
        kind: 05 §2 的 Move.kind，不在本模块判定动作是否合法。
        text: 05 §1 的规范牌面文本，用于单张、对子、三张的点数读音。

    Returns:
        可传给 TTSProvider 的非空文本；未知牌型/点数抛 TTSError。
    """
    if taunt is not None and taunt.strip():
        return taunt
    if kind in ANNOUNCEMENTS:
        return ANNOUNCEMENTS[kind]
    if kind not in RANK_PREFIXES or not text or text[0] not in RANK_NAMES:
        raise TTSError("系统报牌需要已知牌型和规范牌面")
    return RANK_PREFIXES[kind] + RANK_NAMES[text[0]]
