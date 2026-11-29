"""T23 tournament 离线预检/模拟报告；不读秘密、不解析响应账本、不支持 live。"""

import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal, localcontext
from fractions import Fraction
from itertools import chain
from typing import Never

from pkddz.agents import TokenPrice, Usage, require_price
from pkddz.engine import ActionPlayed, ActionRejected
from pkddz.stats import GameSnapshot, Scoreboard, StatsError, build_scoreboard
from pkddz.store import LlmCall
from pkddz.tournament._lifecycle import ScheduledGame, schedule
from pkddz.tournament.config import AgentConfig, ConfigError, LoadedTrack
from pkddz.tournament.dealset import dealset_id
from pkddz.tournament.runner import RunResult

PILOT_DEALS = 2
PILOT_GAMES = 12
_PROVIDERS = frozenset(("openai", "anthropic", "gemini"))
_REASONING = {
    "openai": "reasoning_effort",
    "anthropic": "thinking",
    "gemini": "thinking_config",
}


@dataclass(frozen=True)
class PilotPlan:
    """复用 T15 schedule 的十二局计划；不保存凭证或创建任何工厂。"""

    track_id: str
    dealset_id: str
    games: tuple[ScheduledGame, ...]
    agents: tuple[AgentConfig, ...]
    prices: tuple[TokenPrice, ...]


@dataclass(frozen=True)
class CallAccounting:
    """绑定持久 call_id/attempt_id 的合成精确证据；可信 T20 桥接仍待另卡。"""

    call_id: int
    attempt_id: str
    usage: Usage | None
    cost_usd: Decimal | None

    def __post_init__(self) -> None:
        """拒绝坏 ID、bool、非有限或负费用及错误 usage。"""
        if type(self.call_id) is not int or self.call_id <= 0:
            raise ConfigError("call_id 必须是持久正整数")
        if not isinstance(self.attempt_id, str) or not self.attempt_id.strip():
            raise ConfigError("必须显式提供 attempt_id")
        if self.usage is not None and not isinstance(self.usage, Usage):
            raise ConfigError("usage 必须是 Usage 或未知")
        if self.cost_usd is not None:
            _amount(self.cost_usd)


@dataclass(frozen=True)
class PilotTotals:
    """唯一尝试的资源与事件非法率；cost_usd=None 表示费用 incomplete。"""

    provider: str
    games: int
    calls: int
    input_tokens: int | None
    output_tokens: int | None
    known_cost_usd: Decimal
    cost_usd: Decimal | None
    latency_ms: int
    submissions: int
    illegal: int


@dataclass(frozen=True)
class PilotReport:
    """离线事实及当次 runner 结果；simulation_complete 不等于 AC09。"""

    plan: PilotPlan
    run: RunResult
    games: tuple[GameSnapshot, ...]
    scoreboard: Scoreboard | None
    finished_games: int
    simulation_complete: bool
    providers: tuple[PilotTotals, ...]
    total: PilotTotals


def preflight_pilot(
    track: LoadedTrack,
    prices: Mapping[str, TokenPrice],
    credential_exists: Callable[[str], bool],
) -> PilotPlan:
    """检查显式资源并返回计划；缺项抛 ValueError，回调只返回凭证存在性。"""
    _amount(track.config.cost_cap_usd)
    if track.config.cost_cap_usd <= 0:
        raise ConfigError("cost_cap_usd 必须显式为正")
    if len(track.dealset.deals) != PILOT_DEALS:
        raise ConfigError("小赛必须恰好两副牌")
    if tuple(agent.id for agent in track.agents) != track.config.agents:
        raise ConfigError("选手身份与赛道引用不一致")
    if {agent.provider for agent in track.agents} != _PROVIDERS:
        raise ConfigError("必须明确提供三家各一名选手")
    rates = tuple(_price(agent, prices) for agent in track.agents)
    if not callable(credential_exists):
        raise ConfigError("必须提供凭证存在性布尔回调")
    if any(credential_exists(agent.api_key_env) is not True for agent in track.agents):
        raise ConfigError("凭证存在性必须显式为真")
    identity, games = dealset_id(track.dealset), schedule(track)
    return PilotPlan(track.config.id, identity, games, track.agents, rates)


def _price(agent: AgentConfig, prices: Mapping[str, TokenPrice]) -> TokenPrice:
    if not agent.model_id.strip() or not re.fullmatch(
        r"[A-Z][A-Z0-9_]*", agent.api_key_env
    ):
        raise ConfigError("必须明确模型 ID 和受控凭证名称")
    key = _REASONING[agent.provider]
    if set(agent.params) != {key, "max_output_tokens"}:
        raise ConfigError("必须明确推理参数和输出上限")
    if not _explicit_choice(agent.provider, agent.params[key]):
        raise ConfigError("推理参数不得为空或布尔值")
    maximum = agent.params["max_output_tokens"]
    if type(maximum) is not int or maximum <= 0:
        raise ConfigError("输出上限必须为正整数")
    json.dumps(agent.params, allow_nan=False)
    price = require_price(prices, agent.model_id)
    if not isinstance(price, TokenPrice):
        raise ConfigError("必须显式注入完整 TokenPrice")
    return price


def _explicit_choice(provider: str, value: object) -> bool:
    if provider == "openai":
        return isinstance(value, str) and bool(value.strip())
    if not isinstance(value, dict):
        return False
    keys = {"anthropic": ("type",), "gemini": ("thinking_budget", "thinking_level")}
    choices = tuple(value[key] for key in keys[provider] if key in value)
    if len(choices) != 1:
        return False
    choice = choices[0]
    return type(choice) is int or (isinstance(choice, str) and bool(choice.strip()))


def run_live_pilot(_plan: PilotPlan) -> Never:
    """无条件拒绝真实执行；没有模型/费用授权，也没有获批的 SDK 组装入口。"""
    raise ConfigError("真实未运行：live 执行未授权，可信 SDK 组装须另卡审查")


def build_pilot_report(
    plan: PilotPlan,
    games: Sequence[GameSnapshot],
    run: RunResult,
    accounting: Sequence[CallAccounting] = (),
) -> PilotReport:
    """stats 验证事件/轮座，污染或矛盾抛 ValueError；按唯一 attempt 统计。"""
    expected = {item.record.id: item for item in plan.games}
    for game in games:
        _check_game(plan, expected, game)
    board = None
    if games:
        board = build_scoreboard(games, plan.track_id)
    calls = tuple(chain.from_iterable(game.calls for game in games))
    ledger = _ledger(calls, accounting, plan)
    unique = _unique_calls(calls, ledger)
    rows = tuple(
        _totals(agent.provider, games, unique, ledger, plan) for agent in plan.agents
    )
    finished = sum(game.game.status == "FINISHED" for game in games)
    complete = finished == PILOT_GAMES and run == RunResult(PILOT_GAMES, 0, 0, None)
    total = _totals("total", games, unique, ledger, plan)
    return PilotReport(plan, run, tuple(games), board, finished, complete, rows, total)


def _check_game(
    plan: PilotPlan, expected: Mapping[str, ScheduledGame], game: GameSnapshot
) -> None:
    record = game.game
    if record.id not in expected or record.track_id != plan.track_id:
        raise ConfigError("报告含计划外局或跨赛道污染")
    planned = expected[record.id].record
    actual = (record.deal_id, record.perm_idx, record.seat_map)
    if actual != (planned.deal_id, planned.perm_idx, planned.seat_map):
        raise ConfigError("报告局身份与 T15 计划不符")
    deal = expected[record.id].rotation.deal
    hands = (tuple(sorted((*deal.hands[0], *deal.bottom))), *deal.hands[1:])
    for event in game.events:
        if event.type == "GameCreated" and event.payload.dealset_id != plan.dealset_id:
            raise ConfigError("报告牌组哈希不符")
        if event.type == "Dealt" and (event.payload.hands, event.payload.bottom) != (
            hands,
            deal.bottom,
        ):
            raise ConfigError("报告发牌与计划不符")
    turns = {
        event.payload.turn_id: event.payload.seat
        for event in game.events
        if event.type == "TurnStarted"
    }
    if any(turns.get(call.turn_id) != call.seat for call in game.calls):
        raise StatsError("调用回合与实际活动座位不符；选手归属仍由 stats 核验")


def _ledger(
    calls: Sequence[LlmCall], accounting: Sequence[CallAccounting], plan: PilotPlan
) -> dict[int, CallAccounting]:
    ledger = {item.call_id: item for item in accounting}
    if len(ledger) != len(accounting) or set(ledger) - {call.id for call in calls}:
        raise ConfigError("账本重复或没有对应持久调用")
    prices = dict(zip((agent.id for agent in plan.agents), plan.prices, strict=True))
    for call in calls:
        proof = ledger.get(call.id or 0)
        if proof is not None:
            _check_accounting(call, proof, prices[call.agent_id])
    return ledger


def _check_accounting(call: LlmCall, proof: CallAccounting, price: TokenPrice) -> None:
    request = call.request
    if not isinstance(request, dict) or request.get("attempt_id") != proof.attempt_id:
        raise ConfigError("账本 attempt 与持久调用不符")
    if proof.usage is not None and (call.input_tokens, call.output_tokens) != (
        proof.usage.input_tokens,
        proof.usage.output_tokens,
    ):
        raise ConfigError("账本 token 与持久调用不符")
    if proof.cost_usd is not None:
        if proof.usage is None or price.cost(proof.usage) != proof.cost_usd:
            raise ConfigError("精确费用与显式价格/usage 不符")
        if float(proof.cost_usd) != call.cost_usd:
            raise ConfigError("精确费用与持久兼容标量不符")


def _unique_calls(
    calls: Sequence[LlmCall], ledger: Mapping[int, CallAccounting]
) -> tuple[LlmCall, ...]:
    unique: dict[tuple[str, str, str | int], LlmCall] = {}
    for call in calls:
        proof = ledger.get(call.id or 0)
        attempt: str | int = call.id or 0
        if isinstance(call.request, dict):
            identifier = call.request.get("attempt_id")
            if isinstance(identifier, str) and identifier.strip():
                attempt = identifier
        key = (call.game_id, call.agent_id, attempt)
        previous = unique.get(key)
        if previous is not None:
            old = ledger.get(previous.id or 0)
            if old is None or proof is None:
                raise ConfigError("重复持久 attempt 缺少逐行精确证据")
            same_call = previous.model_copy(update={"id": call.id}) == call
            same_proof = replace(old, call_id=proof.call_id) == proof
            if not same_call or not same_proof:
                raise ConfigError("相同 attempt 存在矛盾日志")
        unique[key] = call
    return tuple(unique.values())


def _totals(
    provider: str,
    games: Sequence[GameSnapshot],
    calls: Sequence[LlmCall],
    ledger: Mapping[int, CallAccounting],
    plan: PilotPlan,
) -> PilotTotals:
    agents = {item.id for item in plan.agents if provider in ("total", item.provider)}
    selected = tuple(call for call in calls if call.agent_id in agents)
    proofs = tuple(ledger.get(call.id or 0) for call in selected)
    costs = tuple(
        item.cost_usd
        for item in proofs
        if item is not None and item.cost_usd is not None
    )
    known = _sum_decimal(costs)
    input_tokens, output_tokens = _tokens(proofs)
    exact = None
    if selected and len(costs) == len(selected):
        exact = known
    submissions = tuple(
        chain.from_iterable(_submissions(game, agents) for game in games)
    )
    return PilotTotals(
        provider,
        len(games),
        len(selected),
        input_tokens,
        output_tokens,
        known,
        exact,
        sum(call.latency_ms for call in selected),
        len(submissions),
        sum(isinstance(event, ActionRejected) for event in submissions),
    )


def _submissions(
    game: GameSnapshot, agents: set[str]
) -> tuple[ActionPlayed | ActionRejected, ...]:
    actions = tuple(
        event
        for event in game.events
        if isinstance(event, ActionPlayed | ActionRejected)
    )
    return tuple(
        event
        for event in actions
        if game.game.seat_map[str(event.payload.seat)] in agents
    )


def _tokens(proofs: Sequence[CallAccounting | None]) -> tuple[int | None, int | None]:
    if not proofs or any(item is None or item.usage is None for item in proofs):
        return None, None
    usages = tuple(item.usage for item in proofs if item is not None)
    known = tuple(item for item in usages if item is not None)
    return sum(item.input_tokens for item in known), sum(
        item.output_tokens for item in known
    )


def _amount(value: object) -> None:
    if not isinstance(value, Decimal) or not value.is_finite() or value < 0:
        raise ConfigError("金额必须为有限非负 Decimal，拒绝 bool/NaN/Inf")


def _sum_decimal(values: Sequence[Decimal]) -> Decimal:
    exact = sum((Fraction(value) for value in values), Fraction(0))
    precision = len(str(exact.numerator)) + len(str(exact.denominator))
    with localcontext() as context:
        context.prec = max(context.prec, precision)
        return Decimal(exact.numerator) / Decimal(exact.denominator)


def _mean(value: int | Decimal | None, count: int) -> str:
    if value is None or count == 0:
        return "null"
    return str(Decimal(value) / count)


def render_pilot_markdown(report: PilotReport) -> str:
    """输出无请求内容的模拟报告，列明实际局、每局均值分母和未知费用。"""
    rows = (*report.providers, report.total)
    totals = "\n".join(_render_totals(item) for item in rows)
    details = "\n".join(_render_game(item) for item in report.games)
    return f"""# T23 成本报告（模拟/真实未运行）

模拟三家标签，不代表三家 SDK 实际参与；AC09 未验证。
牌组 SHA-256：`{report.plan.dealset_id}`
计划 {len(report.plan.games)} 局；实际 FINISHED {report.finished_games} 局。
当次 runner：{report.run}；模拟完整：{report.simulation_complete}。
耗时为唯一尝试 latency_ms 合计；每局均值分母为已观察唯一局。
非法率 = ActionRejected / (ActionPlayed + ActionRejected)，无分母为 null。
精确账本由调用方提供；缺证据 incomplete/null，已知小计不代表总额。
末列为每局平均 input/output/USD/ms，同分母为该行局数。

| provider | 局 | 调用 | in/out | known/total USD | ms | 非法/提交 | 非法率 | 每局均值 |
|---|---:|---:|---|---|---:|---|---:|---|
{totals}

实际局明细（缺失/失败不补造）：

| game_id | deal_id | perm | seats 0/1/2 | status | scores |
|---|---|---:|---|---|---|
{details}
"""


def _render_totals(item: PilotTotals) -> str:
    values = (item.input_tokens, item.output_tokens, item.cost_usd, item.latency_ms)
    means = "/".join(_mean(value, item.games) for value in values)
    rate = _mean(item.illegal, item.submissions)
    return (
        f"| {_cell(item.provider)} | {item.games} | {item.calls} | "
        f"{_cell(item.input_tokens)}/{_cell(item.output_tokens)} | "
        f"{item.known_cost_usd}/{_cell(item.cost_usd)} | {item.latency_ms} | "
        f"{item.illegal}/{item.submissions} | {rate} | "
        f"{means} |"
    )


def _cell(value: object) -> str:
    if value is None:
        return "null (incomplete)"
    return str(value).replace("|", "&#124;").replace("\n", " ").replace("\r", " ")


def _render_game(item: GameSnapshot) -> str:
    game = item.game
    scores: object = None
    if game.result is not None:
        scores = game.result["scores"]
    seats = "/".join(game.seat_map.values())
    cells = (game.id, game.deal_id, game.perm_idx, seats, game.status, scores)
    return "| " + " | ".join(_cell(cell) for cell in cells) + " |"
