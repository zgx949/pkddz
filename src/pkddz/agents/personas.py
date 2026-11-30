"""Fixed physical-seat performance profiles; never opponent observations."""

from dataclasses import dataclass

from pkddz.agents.tool_models import Observation
from pkddz.core import Move
from pkddz.store import JsonObject


@dataclass(frozen=True)
class PersonaProfile:
    """A voice's stable identity survives landlord rotation."""

    name: str
    nickname: str
    voice: str
    style: str
    taunt_example: str
    reason_example: str


PERSONAS = (
    PersonaProfile(
        "傲娇俏皮",
        "团团 / 小俏",
        "俏皮女声 3.0",
        "聪明爱秀、嘴硬心软；大牌得意挑衅，被压就俏皮找借口。",
        "哼，这张大牌可是我的底气",
        "表面笑嘻嘻，先用小牌探探对面的二",
    ),
    PersonaProfile(
        "TVB御姐",
        "阿姐 / 港风赌后",
        "TVB女声 3.0",
        "优雅毒舌、港剧台词腔，冷静拆牌，气场全开。",
        "做人呢最紧要开心，不过这把我要赢",
        "先保住对子控场，靓牌也要讲出场次序",
    ),
    PersonaProfile(
        "安逸川妹",
        "川妹儿",
        "安逸川妹 3.0",
        "巴适爽朗、棋牌室话痨，自然使用莫慌、巴适、要得嘛等川渝口语。",
        "莫慌嘛，勒个牌才刚刚开场",
        "先把散牌送走，留个大牌兜底才巴适",
    ),
)


def persona_prompt(physical_seat: int | None, *, bidding: bool = False) -> str:
    """Opt-in suffix keeps explicitly persona-free legacy prompts identical."""
    if physical_seat is None:
        return ""
    profile = PERSONAS[physical_seat]
    identity = (
        f"\n\n固定物理席 {physical_seat} 人设：{profile.name}（{profile.nickname}），"
        f"声线：{profile.voice}。换地主不换人设。{profile.style}"
        "人设只影响演出，不改变规则、合法动作或本人信息边界。"
    )
    if bidding:
        return identity + "叫抢仍只提交submit_bid的既有三字段，不添加演出参数。"
    return identity + (
        "每次submit_action必须填写taunt、reason、emotion。"
        "taunt为8~24字、最多30字的短促口语嘴炮，会被念出；不要[...]标签或多余标点。"
        "reason为12~36字、最多40字的观众专属内心OS：公开牌局判断加一点小剧场，"
        "表达对未知牌的猜测而非伪称知道对手手牌；对手看不到，绝不对外复述。"
        "emotion按真实局势选neutral/thinking/smug/shocked/happy/sad/angry。"
        f"嘴炮示例：{profile.taunt_example}。OS示例：{profile.reason_example}。"
    )


def bot_drama(
    move: Move | None, observation: Observation, seat: int | None
) -> JsonObject:
    """Sparse public-information flavor, with no ordinary spoken filler."""
    if seat is None or move is None:
        return {}
    remaining = len(observation.my_hand) - len(move.text)
    reasons = {
        "bomb": "这手炸弹争回主动，接下来还得防对面大牌",
        "rocket": "双王拿回出牌权，这回可以安心安排散牌了",
        "straight": "顺子一口气送走散牌，后面还要留住接牌机会",
        "plane": "连着的三张一起走，手里剩的散牌要留心",
        "plane_with_singles": "飞机带走零碎，别高兴太早还得算余牌",
        "plane_with_pairs": "对子搭飞机一起走，接下来争取再拿一手",
    }
    reason = reasons.get(move.kind.value)
    if move.kind.value != "pass" and remaining == 1:
        reason = "只剩最后一张了，先看看谁还留着大牌拦我"
    if reason is None:
        return {}
    return {"reason": reason, "emotion": "thinking"}
