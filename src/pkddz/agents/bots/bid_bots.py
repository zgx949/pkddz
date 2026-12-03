"""agents 层本地竞叫 Bot：本人观测→真实工具，不伪造模型调用。"""

from dataclasses import dataclass
from uuid import uuid4

from pkddz.agents.runtime.agent_clock import TurnRuntime
from pkddz.agents.runtime.agent_execution import ToolExecution, queue_tool
from pkddz.agents.runtime.agent_retry import RetryRunner
from pkddz.agents.runtime.agent_submission import BID_SUBMISSION
from pkddz.agents.runtime.agent_types import AgentFault, PlayerBoundary, ToolInvocation
from pkddz.agents.runtime.base import DriverPolicy, TurnOutcome
from pkddz.engine import bid_observation

__all__ = ["BidBotTurn", "decide_bid", "run_bid_bot"]


@dataclass(frozen=True)
class BidBotTurn:
    """仅当前本人的账户/窄边界/观测/策略，没有全知状态。"""

    runtime: TurnRuntime
    boundary: PlayerBoundary
    observation: bid_observation.BidObservation
    policy: DriverPolicy


def decide_bid(observation: bid_observation.BidObservation) -> ToolInvocation:
    """简单且确定的首版本地策略；没有模型及审计伪身份。"""
    if not observation.is_my_turn or not observation.legal_actions:
        raise ValueError("Bot需要本人开放决策")
    action = "no_rob"
    if "call" in observation.legal_actions:
        action = "call"
    if action not in observation.legal_actions:
        raise ValueError("Bot没有合法动作")
    return ToolInvocation(uuid4().hex, "submit_bid", {"action": action})


async def run_bid_bot(turn: BidBotTurn) -> TurnOutcome:
    """复用原 RetryRunner/ToolExecution，S1记录真实工具而非模型Started。"""
    runner = RetryRunner(
        turn.runtime, turn.boundary, turn.policy.retry, turn.policy.wait
    )
    execution = ToolExecution(runner, _new_id)
    queued = queue_tool(
        decide_bid(turn.observation),
        turn.runtime.turn_id,
        _new_id,
        submission_binding=BID_SUBMISSION,
    )
    try:
        result = await execution.execute(queued)
    except AgentFault as fault:
        await turn.boundary.fault(fault)
        return TurnOutcome.FORFEITED
    if result.accepted:
        return TurnOutcome.ACCEPTED
    if result.terminal:
        return TurnOutcome.TERMINAL
    raise RuntimeError("本地Bot未完成合法竞叫提交")


def _new_id() -> str:
    return uuid4().hex
