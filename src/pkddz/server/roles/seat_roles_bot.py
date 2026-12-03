"""Local deterministic decisions with snapshot-selected performance, never an LLM."""

import asyncio

from pydantic import TypeAdapter

from pkddz.agents import (
    Observation,
    ProviderRequest,
    ProviderResponse,
    ToolInvocation,
    Usage,
    banter,
    bot_banter,
    greedy_bot,
    personas,
    random_bot,
)
from pkddz.core import RulesConfig, classify, legal_moves, parse
from pkddz.store import JsonObject

_JSON = TypeAdapter(JsonObject)


class BotProvider:
    """只消费本玩家公开 Observation；不接收 runtime、引擎或全知状态。"""

    def __init__(
        self,
        kind: str,
        rules: RulesConfig,
        persona_seat: int | None = None,
        *,
        role: personas.RolePerformance | None = None,
    ) -> None:
        """策略及公开规则由可信本地装配指定。"""
        self.kind = kind
        self.rules = rules
        self.persona_seat = persona_seat
        self.role = role

    async def complete(self, request: ProviderRequest) -> ProviderResponse:
        """返回原生 submit_action 工具调用，由原 BaseAgent/窄桥执行及审计。"""
        await asyncio.sleep(0)
        observation = _observation(request)
        previous = None
        if not observation.must_lead and observation.last_move is not None:
            previous = classify(parse(observation.last_move.text), self.rules)
        moves = tuple(legal_moves(parse(observation.my_hand), previous, self.rules))
        decision = greedy_bot(moves)
        if self.kind == "random_bot":
            decision = random_bot(moves)
        return ProviderResponse(
            calls=(
                ToolInvocation(
                    request.attempt_id,
                    "submit_action",
                    {
                        "cards": decision.text,
                        "taunt": None,
                        **bot_banter.bot_drama(
                            classify(parse(decision.text), self.rules),
                            observation,
                            self.persona_seat,
                            banter.request_taunts(request.messages),
                            role=self.role,
                        ),
                    },
                ),
            ),
            usage=Usage(0, 0),
            raw={"provider": self.kind},
        )


def _observation(request: ProviderRequest) -> Observation:
    for message in reversed(request.messages):
        if "observation" in message:
            return Observation.model_validate(
                _JSON.validate_python(message["observation"])
            )
    raise ValueError("Arena bot requires public observation")
