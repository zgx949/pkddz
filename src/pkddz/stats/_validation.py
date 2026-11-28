"""stats 层核对真实事件、派生缓存与六轮座，不猜测缺失比赛事实。"""

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import chain, permutations

from pkddz.core import Side, official_scores
from pkddz.engine import FoldError, GameForfeited, GameState, fold
from pkddz.stats._models import DealKey, GameSnapshot, StatsError
from pkddz.stats.bootstrap import GAMES_PER_DEAL

_SEATS = ("0", "1", "2")
_PERMUTATIONS = tuple(permutations(range(len(_SEATS))))


@dataclass(frozen=True)
class ValidatedGame:
    """已核验的原始快照和事件折叠状态；缺事件的占位局 state 为空。"""

    snapshot: GameSnapshot
    state: GameState | None

    @property
    def key(self) -> DealKey:
        """返回含牌组集身份的交集键，缺事件抛 StatsError。"""
        if self.state is None:
            raise StatsError(f"{self.snapshot.game.id}: 缺少 GameCreated")
        payload = self.state.created.payload
        return payload.dealset_id, payload.deal_id


def validate_games(games: Sequence[GameSnapshot]) -> tuple[ValidatedGame, ...]:
    """拒绝重复局/轮座和无效事件，按游戏 ID 返回核验结果。"""
    identifiers = [item.game.id for item in games]
    slots = [
        (item.game.track_id, item.game.deal_id, item.game.perm_idx) for item in games
    ]
    if len(set(identifiers)) != len(identifiers):
        raise StatsError("重复 game_id，禁止重复统计或自行选择结果")
    if len(set(slots)) != len(slots):
        raise StatsError("重复 track/deal/perm_idx，禁止自行选择持久结果")
    calls = tuple(chain.from_iterable(item.calls for item in games))
    call_identifiers = [call.id for call in calls]
    if None in call_identifiers or len(set(call_identifiers)) != len(call_identifiers):
        raise StatsError("调用日志缺持久 ID 或跨局重复")
    ordered = sorted(games, key=lambda item: item.game.id)
    return tuple(_validate_game(item) for item in ordered)


def _validate_game(snapshot: GameSnapshot) -> ValidatedGame:
    game = snapshot.game
    _participants(snapshot)
    if not snapshot.events:
        if game.status != "CREATED" or game.result is not None or snapshot.calls:
            raise StatsError(f"{game.id}: 缺事件但已有状态/结果/调用日志")
        return ValidatedGame(snapshot, None)
    try:
        state = fold(snapshot.events)
    except FoldError as error:
        raise StatsError(f"{game.id}: 无效事件: {error}") from error
    _metadata(snapshot, state)
    _result(snapshot, state)
    _clocks(state)
    _calls(snapshot, state)
    return ValidatedGame(snapshot, state)


def _metadata(snapshot: GameSnapshot, state: GameState) -> None:
    game = snapshot.game
    created = state.created
    actual = (game.id, game.deal_id, game.perm_idx, game.seat_map)
    expected = (
        created.game_id,
        created.payload.deal_id,
        created.payload.perm_idx,
        dict(created.payload.seat_map),
    )
    if actual != expected or game.status != state.status.value:
        raise StatsError(f"{game.id}: 元数据/状态缓存与事件矛盾")


def _participants(snapshot: GameSnapshot) -> None:
    game = snapshot.game
    agents = tuple(game.seat_map.values())
    if len(set(agents)) != len(_SEATS) or any(not agent for agent in agents):
        raise StatsError(f"{game.id}: 三座位必须是三个非空不同选手")


def _result(snapshot: GameSnapshot, state: GameState) -> None:
    game = snapshot.game
    expected = None
    if state.result is not None:
        expected = state.result.payload.model_dump(mode="json")
        winner = Side(state.result.payload.winner_side)
        if state.result.payload.scores != official_scores(winner, 0):
            raise StatsError(f"{game.id}: 终局 scores 不符合正式赛 ±2/±1")
    if game.result != expected:
        raise StatsError(f"{game.id}: result 缓存与终局事件矛盾")
    if isinstance(state.result, GameForfeited):
        fault = state.result.payload
        if game.seat_map[str(fault.fault_seat)] != fault.fault_agent:
            raise StatsError(f"{game.id}: 责任选手与座位矛盾")


def _clocks(state: GameState) -> None:
    clocks = tuple(event.game_clock_ms for event in state.events)
    if clocks != tuple(sorted(clocks)):
        raise StatsError(f"{state.created.game_id}: 比赛时钟倒退，无法统计决策耗时")


def _calls(snapshot: GameSnapshot, state: GameState) -> None:
    identifiers = [call.id for call in snapshot.calls]
    if None in identifiers or len(set(identifiers)) != len(identifiers):
        raise StatsError(f"{snapshot.game.id}: 调用日志缺持久 ID 或重复")
    turns = _turn_ids(state)
    for call in snapshot.calls:
        _call_owner(call.game_id, call.seat, call.agent_id, snapshot)
        if call.turn_id not in turns:
            raise StatsError(f"{snapshot.game.id}: 调用日志 turn_id 不存在")


def _call_owner(game_id: str, seat: int, agent: str, snapshot: GameSnapshot) -> None:
    game = snapshot.game
    if game_id != game.id or game.seat_map[str(seat)] != agent:
        raise StatsError(f"{game.id}: 调用日志 game/seat/agent 归属矛盾")


def _turn_ids(state: GameState) -> set[int]:
    from_events = [event for event in state.events if event.type == "TurnStarted"]
    return {event.payload.turn_id for event in from_events}


def validate_rotation(games: Sequence[ValidatedGame]) -> None:
    """核验同牌轮座身份、输入选手顺序和规则；完整性由调用方诊断。"""
    first = games[0].snapshot.game
    base = _base_agents(first.perm_idx, first.seat_map)
    expected = tuple(permutations(base))
    known = tuple(item for item in games if item.state is not None)
    rules = {_rules(item) for item in known}
    cards = {_cards(item) for item in known} - {None}
    if len(rules) > 1 or len(cards) > 1:
        raise StatsError(f"{first.track_id}/{first.deal_id}: 同牌轮座的牌或规则矛盾")
    for item in games:
        game = item.snapshot.game
        actual = _seated_agents(item)
        if actual != expected[game.perm_idx]:
            raise StatsError(f"{game.id}: perm_idx 与固定六轮座映射矛盾")


def _base_agents(perm_idx: int, seat_map: dict[str, str]) -> tuple[str, ...]:
    inverse = sorted(zip(_PERMUTATIONS[perm_idx], _SEATS, strict=True))
    return tuple(seat_map[seat] for _, seat in inverse)


def _seated_agents(game: ValidatedGame) -> tuple[str, ...]:
    return tuple(game.snapshot.game.seat_map[seat] for seat in _SEATS)


def _rules(game: ValidatedGame) -> tuple[object, ...]:
    state = game.state
    if state is None:
        raise StatsError("缺事件，不能比较牌组事实")
    created = state.created.payload
    return (game.key, created.rules_version, str(created.rules_config))


def _cards(game: ValidatedGame) -> tuple[object, ...] | None:
    if game.state is None:
        return None
    dealt = [event.payload for event in game.state.events if event.type == "Dealt"]
    if not dealt:
        return None
    return dealt[0].hands, dealt[0].bottom


def is_complete(games: Sequence[ValidatedGame]) -> bool:
    """仅六个唯一轮座均有真实终局事件时返回 True。"""
    return len(games) == GAMES_PER_DEAL and all(_finished(item) for item in games)


def _finished(game: ValidatedGame) -> bool:
    return game.state is not None and game.state.result is not None
