"""stats 层从已核验的完整牌组计算正式成绩、角色、耗时及账面资源。"""

from collections.abc import Sequence
from itertools import chain
from math import fsum

from pkddz.engine import (
    ActionPlayed,
    GameForfeited,
    GameState,
    TurnStarted,
)
from pkddz.stats._models import (
    AgentScore,
    RecordedUsage,
    StatsError,
    TeammateRate,
    WinRate,
)
from pkddz.stats._selection import CompleteDeal
from pkddz.stats._validation import ValidatedGame
from pkddz.stats.bootstrap import BootstrapConfig, bootstrap_mean
from pkddz.store import LlmCall


def agent_score(
    agent: str, deals: Sequence[CompleteDeal], config: BootstrapConfig
) -> AgentScore:
    """计算单名选手的完整牌组指标，空样本的比率/均分/耗时/区间为 None。"""
    groups = tuple(games for _, games in deals)
    games = tuple(chain.from_iterable(groups))
    totals = tuple(_deal_total(agent, group) for group in groups)
    landlord = tuple(item for item in games if _seat(agent, item) == 0)
    farmers = tuple(item for item in games if _seat(agent, item) != 0)
    teammates = sorted({_teammate(agent, item) for item in farmers})
    rates = tuple(_teammate_rate(agent, teammate, farmers) for teammate in teammates)
    decisions = tuple(
        chain.from_iterable(_decision_times(agent, item) for item in games)
    )
    calls = tuple(chain.from_iterable(_agent_calls(agent, item) for item in games))
    faults = sum(_fault(agent, item) for item in games)
    return AgentScore(
        agent,
        sum(totals),
        len(games),
        _mean(sum(totals), len(games)),
        _win_rate(agent, landlord),
        rates,
        len(deals),
        faults,
        len(decisions),
        _mean(sum(decisions), len(decisions)),
        _usage(calls),
        bootstrap_mean(totals, config),
    )


def _state(game: ValidatedGame) -> GameState:
    if game.state is None or game.state.result is None:
        raise StatsError(f"{game.snapshot.game.id}: 不完整局进入指标计算")
    return game.state


def _seat(agent: str, game: ValidatedGame) -> int:
    seats = game.snapshot.game.seat_map
    return next(int(seat) for seat in seats if seats[seat] == agent)


def _score(agent: str, game: ValidatedGame) -> int:
    result = _state(game).result
    if result is None:
        raise StatsError("缺终局积分")
    return result.payload.scores[_seat(agent, game)]


def _deal_total(agent: str, games: Sequence[ValidatedGame]) -> int:
    return sum(_score(agent, game) for game in games)


def _win_rate(agent: str, games: Sequence[ValidatedGame]) -> WinRate:
    wins = sum(_score(agent, game) > 0 for game in games)
    return WinRate(wins, len(games), _mean(wins, len(games)))


def _teammate(agent: str, game: ValidatedGame) -> str:
    seats = game.snapshot.game.seat_map
    return next(seats[seat] for seat in ("1", "2") if seats[seat] != agent)


def _teammate_rate(
    agent: str, teammate: str, games: Sequence[ValidatedGame]
) -> TeammateRate:
    selected = tuple(item for item in games if _teammate(agent, item) == teammate)
    return TeammateRate(teammate, _win_rate(agent, selected))


def _fault(agent: str, game: ValidatedGame) -> bool:
    result = _state(game).result
    return isinstance(result, GameForfeited) and result.payload.fault_agent == agent


def _decision_times(agent: str, game: ValidatedGame) -> tuple[int, ...]:
    # FR-STAT-03：整回合比赛时钟耗时，分母是决策而非工具/模型调用数。
    current: TurnStarted | None = None
    times: list[int] = []
    for event in _state(game).events:
        if isinstance(event, TurnStarted):
            current = event
        if isinstance(event, (ActionPlayed, GameForfeited)) and current is not None:
            _record_time(agent, game, current, event.game_clock_ms, times)
            current = None
    return tuple(times)


def _record_time(
    agent: str, game: ValidatedGame, turn: TurnStarted, end: int, times: list[int]
) -> None:
    if game.snapshot.game.seat_map[str(turn.payload.seat)] == agent:
        times.append(end - turn.game_clock_ms)


def _agent_calls(agent: str, game: ValidatedGame) -> tuple[LlmCall, ...]:
    return tuple(call for call in game.snapshot.calls if call.agent_id == agent)


def _usage(calls: Sequence[LlmCall]) -> RecordedUsage:
    if not calls:
        return RecordedUsage(0, None, None, None)
    cost: float | None = fsum(call.cost_usd for call in calls)
    if any(_unpriced(call) for call in calls):
        cost = None
    return RecordedUsage(
        len(calls),
        sum(call.input_tokens for call in calls),
        sum(call.output_tokens for call in calls),
        cost,
    )


def _unpriced(call: LlmCall) -> bool:
    if not isinstance(call.response, dict):
        return False
    accounting = call.response.get("accounting")
    return (
        isinstance(accounting, dict) and accounting.get("reason") == "unpriced_gateway"
    )


def _mean(total: int, count: int) -> float | None:
    if count == 0:
        return None
    return total / count
