"""Pure spicy bot performance pools, independent of decisions and hidden state."""

from collections.abc import Sequence

from pkddz.agents.performance.banter import PublicTaunt
from pkddz.agents.performance.personas import RolePerformance
from pkddz.agents.tooling.tool_models import Observation
from pkddz.core import Move
from pkddz.store import JsonObject

_BIG_RANK = 11
_LINES = {
    "call": (
        "我靠，地主我来！菜鸡靠边",
        "呢铺我做地主，收皮啦",
        "地主老子来，瓜娃子搞快点",
    ),
    "rob": (
        "卧槽还敢抢？地主归我",
        "痴线，呢铺我食硬你",
        "抢个锤子，老子今天按起你们打",
    ),
    "no_call": ("这把不叫，别磨叽", "唔叫，睇你点出丑", "不叫嘛，莫整些烂牌"),
    "no_rob": ("不抢，等着收拾你", "唔抢，睇你有几巴闭", "不抢，等到看你出洋相"),
    "bomb": ("我靠，炸不死你这菜鸡", "我顶你个肺，炸到你收皮", "要得嘛看老子炸死你"),
    "rocket": ("王炸！菜鸡滚边去", "王炸！呢铺我食硬你", "王炸！瓜娃子服不服嘛"),
    "big": ("卧槽，这都压不住你？", "扑街仔，仲敢大过我？", "锤子哦，看老子压起你打"),
    "pass": ("过！菜鸡别得意太早", "唔要，痴线睇你威几耐", "不要，瓜娃子莫得意"),
    "one": ("报单！菜鸡睡醒没", "剩一张，你系咪未瞓醒啊", "报单咯！瓜娃子搞快点"),
    "two": ("报双！别磨叽等我赢", "剩两张，收皮啦你", "报双！老子要跑咯"),
    "play": (
        "别磨叽！你这牌打得跟梦游似的",
        "痴线，你系咪未瞓醒啊",
        "搞快点嘛磨蹭啥子",
    ),
}
_CURSES = ("我靠，", "痴线，", "锤子哦，")
_REASONS = {
    "call": "叫地主先争主动，后面看公开牌再收拾他们",
    "rob": "抢回地主，先理顺牌型再开火",
    "no_call": "这手不叫，等下家先亮态度再怼",
    "no_rob": "先不抢，出牌再争节奏收拾他们",
    "bomb": "用炸弹夺回主动，别得意还得防大牌",
    "rocket": "双王收回出牌权，先清散牌再怼人",
    "big": "大牌压回主动，再理顺烂散牌",
    "pass": "这手先过，忍一嘴等下一次接牌机会",
    "one": "只剩最后一张，留心谁还拦得住我",
    "two": "剩两张，先算公开大牌再跑路",
    "play": "先送烂散牌，留住接牌机会再收拾他们",
}
_REPLIES = ("少放屁，菜鸡看牌！", "收皮啦，睇牌啦你！", "瓜娃子少扯，看老子出牌！")


def bid_drama(action: str, seat: int) -> JsonObject:
    """Reusable bid lines are NOT submitted or claimed as public speech."""
    return {
        "taunt": _LINES[action][seat],
        "reason": _CURSES[seat] + _REASONS[action],
        "emotion": "angry",
    }


def bot_drama(
    move: Move | None,
    observation: Observation,
    seat: int | None,
    recent_taunts: Sequence[PublicTaunt] = (),
    *,
    role: RolePerformance | None = None,
) -> JsonObject:
    """Deterministic half-turn retorts keep decisions and randomness untouched."""
    if seat is None or move is None:
        return {}
    if role is not None:
        return _role_drama(move, observation, seat, recent_taunts, role)
    action = _action(move, len(observation.my_hand) - len(move.text))
    taunt = _LINES[action][seat]
    target = _target(recent_taunts, seat)
    if target is not None and (observation.turn_id + seat) % 2 == 0:
        taunt = f"{target.physical_seat}号席，{_REPLIES[seat]}"
    return {
        "taunt": taunt,
        "reason": _CURSES[seat] + _REASONS[action],
        "emotion": "angry",
    }


def _action(move: Move, remaining: int) -> str:
    kind = move.kind.value
    if kind in ("pass", "bomb", "rocket"):
        return kind
    if remaining in (1, 2):
        return {1: "one", 2: "two"}[remaining]
    if move.main_rank >= _BIG_RANK:
        return "big"
    return "play"


def _target(recent: Sequence[PublicTaunt], seat: int) -> PublicTaunt | None:
    for item in reversed(recent):
        if item.physical_seat != seat and (item.text or item.action == "抢地主"):
            return item
    return None


def _role_drama(
    move: Move,
    observation: Observation,
    seat: int,
    recent: Sequence[PublicTaunt],
    role: RolePerformance,
) -> JsonObject:
    """Local presets select fixed lines; custom/neutral honestly use a calm fallback."""
    action = _action(move, len(observation.my_hand) - len(move.text))
    if role.preset_index is None:
        return {
            "taunt": "稳住节奏，这手我来",
            "reason": "观察公开局势，稳稳寻找出牌机会",
            "emotion": "neutral",
        }
    index = role.preset_index
    taunt = _LINES[action][index]
    target = _target(recent, seat)
    if target is not None and (observation.turn_id + seat) % 2 == 0:
        taunt = f"{target.persona_name}，{_REPLIES[index]}"[:36]
    return {
        "taunt": taunt,
        "reason": _CURSES[index] + _REASONS[action],
        "emotion": "angry",
    }
