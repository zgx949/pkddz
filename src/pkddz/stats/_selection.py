"""stats 层选择完整轮座及跨赛道交集，保留每项排除原因。"""

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import groupby

from pkddz.stats._models import DealKey, Diagnostic, StatsError
from pkddz.stats._validation import ValidatedGame, is_complete, validate_rotation
from pkddz.stats.bootstrap import GAMES_PER_DEAL

type CompleteDeal = tuple[DealKey, tuple[ValidatedGame, ...]]


@dataclass(frozen=True)
class TrackFacts:
    """已校验赛道的选手、完整牌组和排除诊断。"""

    agents: tuple[str, ...]
    complete: tuple[CompleteDeal, ...]
    diagnostics: tuple[Diagnostic, ...]


def select_track(games: Sequence[ValidatedGame], track_id: str) -> TrackFacts:
    """按赛道核验所有轮座，仅收录完整牌组；赛道不存在抛 StatsError。"""
    selected = [item for item in games if item.snapshot.game.track_id == track_id]
    if not selected:
        raise StatsError(f"赛道没有比赛元数据: {track_id}")
    rosters = {_roster(item) for item in selected}
    if len(rosters) != 1:
        raise StatsError(f"{track_id}: 赛道选手名单不一致")
    ordered = sorted(selected, key=lambda item: item.snapshot.game.deal_id)
    groups = groupby(ordered, key=lambda item: item.snapshot.game.deal_id)
    complete: list[CompleteDeal] = []
    diagnostics: list[Diagnostic] = []
    for deal_id, items in groups:
        _select_group(track_id, deal_id, tuple(items), complete, diagnostics)
    return TrackFacts(tuple(sorted(rosters.pop())), tuple(complete), tuple(diagnostics))


def _roster(game: ValidatedGame) -> tuple[str, ...]:
    return tuple(sorted(game.snapshot.game.seat_map.values()))


def _select_group(
    track: str,
    deal: str,
    games: tuple[ValidatedGame, ...],
    complete: list[CompleteDeal],
    diagnostics: list[Diagnostic],
) -> None:
    validate_rotation(games)
    if is_complete(games):
        complete.append((games[0].key, games))
        return
    missing = sorted(set(range(GAMES_PER_DEAL)) - _permutations(games))
    unfinished = sorted(
        item.snapshot.game.perm_idx for item in games if not _done(item)
    )
    no_events = sorted(
        item.snapshot.game.perm_idx for item in games if item.state is None
    )
    diagnostics.append(
        Diagnostic(
            "INCOMPLETE_ROTATION",
            track,
            deal,
            f"missing_perm_idx={missing}; unfinished_perm_idx={unfinished}; "
            f"missing_event_perm_idx={no_events}",
        )
    )


def _permutations(games: tuple[ValidatedGame, ...]) -> set[int]:
    return {item.snapshot.game.perm_idx for item in games}


def _done(game: ValidatedGame) -> bool:
    return game.state is not None and game.state.result is not None


def intersect_tracks(
    track: str, own: TrackFacts, other: TrackFacts
) -> tuple[tuple[CompleteDeal, ...], tuple[Diagnostic, ...]]:
    """取双方完整牌组交集，并核对同牌真实牌面和规则；矛盾抛 StatsError。"""
    other_deals = dict(other.complete)
    included: list[CompleteDeal] = []
    diagnostics: list[Diagnostic] = []
    for key, games in own.complete:
        if key not in other_deals:
            diagnostics.append(
                Diagnostic("NOT_COMMON", track, key[1], "另一赛道未完成")
            )
            continue
        _same_deal(games[0], other_deals[key][0])
        included.append((key, games))
    return tuple(included), tuple(diagnostics)


def _same_deal(left: ValidatedGame, right: ValidatedGame) -> None:
    if left.state is None or right.state is None:
        raise StatsError("完整牌组缺少事件")
    left_created = left.state.created.payload
    right_created = right.state.created.payload
    left_rules = (left_created.rules_version, left_created.rules_config)
    right_rules = (right_created.rules_version, right_created.rules_config)
    if left_rules != right_rules or _cards(left) != _cards(right):
        raise StatsError(f"{left.key}: 跨赛道同牌的牌面或规则不一致")


def _cards(game: ValidatedGame) -> tuple[object, ...]:
    if game.state is None:
        raise StatsError("缺事件，不能核对同牌牌面")
    dealt = [event.payload for event in game.state.events if event.type == "Dealt"]
    return dealt[0].hands, dealt[0].bottom
