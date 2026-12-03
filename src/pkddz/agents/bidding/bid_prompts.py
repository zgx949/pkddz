"""agents 层竞叫提示词，仅消费本人观测及公开规则。"""

import json

from pkddz.agents.performance.personas import RolePerformance, persona_prompt
from pkddz.engine import bid_observation, bid_state
from pkddz.store import JsonObject


def bid_initial_messages(
    observation: bid_observation.BidObservation,
    *,
    persona_seat: int | None = None,
    role: RolePerformance | None = None,
    names: tuple[str, ...] = (),
) -> tuple[JsonObject, ...]:
    """不接受 Header 或全知输入；出牌会话另建且不迁移原生助手历史。"""
    rules = json.dumps(bid_state.bid_rules(), ensure_ascii=False)
    return (
        {
            "role": "system",
            "content": (
                "你正在参加独立竞叫阶段。只根据本人17张手牌与公开叫抢历史决策。"
                "CALL用call/no_call，ROB及RECLAIM用rob/no_rob。"
                "请调用submit_bid，decision_id取观测turn_id；仅文本不完成决策。"
                "你没有已分配角色，不得猜测或索取seed、底牌和对手手牌。"
                f"当前阶段：{observation.phase}。公开规则：{rules}"
                + persona_prompt(persona_seat, bidding=True, role=role, names=names)
            ),
        },
    )
