"""单回合本地保底，仅从当前玩家观测生成合法动作，不伪造模型调用。"""

from dataclasses import dataclass
from uuid import uuid4

from pkddz.agents.bots.policy import greedy_bot
from pkddz.agents.runtime.agent_types import ToolInvocation
from pkddz.agents.tooling.tool_models import Observation
from pkddz.core import RulesConfig, classify, legal_moves, parse
from pkddz.store import JsonObject


@dataclass(frozen=True)
class LocalFallback:
    """可信规则注入；每次只保底当前回合，下一回合仍调用原模型。"""

    rules: RulesConfig

    def __call__(self, observation: JsonObject) -> ToolInvocation:
        """叫抢按当前合法动作选 call/no_rob，出牌复用现有 greedy_bot。"""
        if observation.get("seat_space") == "physical":
            return _bid(observation)
        view = Observation.model_validate(observation)
        previous = None
        if not view.must_lead and view.last_move is not None:
            previous = classify(parse(view.last_move.text), self.rules)
        moves = tuple(legal_moves(parse(view.my_hand), previous, self.rules))
        return ToolInvocation(
            uuid4().hex,
            "submit_action",
            {
                "cards": greedy_bot(moves).text,
                "reason": "本回合模型故障，使用本地合法动作保底。",
            },
        )


def _bid(observation: JsonObject) -> ToolInvocation:
    actions = observation.get("legal_actions")
    if not isinstance(actions, list) or not actions:
        raise ValueError("保底需要当前本人合法竞叫动作")
    action = "no_rob"
    if "call" in actions:
        action = "call"
    if action not in actions:
        action = str(actions[0])
    return ToolInvocation(
        uuid4().hex,
        "submit_bid",
        {
            "action": action,
        },
    )
