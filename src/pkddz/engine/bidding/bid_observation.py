"""engine 层竞叫最小本人观测、观众悬念投影与真实终局表演分。"""

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from types import MappingProxyType
from typing import Literal

from pydantic import StrictBool, StrictInt, field_serializer, field_validator

import pkddz.engine.bidding.bid_events as ev
from pkddz.core import RANK_SYMBOLS, CardId, RulesConfig, ShowFactors, card_id_to_rank
from pkddz.core import show_multiplier as core_multiplier
from pkddz.engine.bidding.bid_state import BidState, bid_rules, budget_at, legal_actions
from pkddz.engine.events import (
    Budget,
    Dealt,
    Event,
    GameCreated,
    GameFinished,
    GameForfeited,
)
from pkddz.engine.state import fold
from pkddz.store import GameRecord, JsonObject, showmatch

__all__ = [
    "BidHistory",
    "BidObservation",
    "CanonicalPlay",
    "bid_observation",
    "canonical_play",
    "query_result",
    "show_result",
    "spectator_view",
    "verify_play",
]


class BidHistory(showmatch.ShowModel):
    """仅公开本人或对手已接受的动作，不含模型私有输入和输出。"""

    decision_id: ev.Positive
    deal_attempt: ev.PhysicalSeat
    physical_seat: ev.PhysicalSeat
    action: ev.Action


class BidObservation(showmatch.ShowModel):
    """固定字段的 bid-v1 输入；只含本人17张与公开竞叫信息。"""

    game_id: str
    mode_id: Literal["happy-call-rob/v1"] = "happy-call-rob/v1"
    seat_space: Literal["physical"] = "physical"
    turn_id: ev.Natural
    phase: ev.Phase
    my_seat: ev.PhysicalSeat
    my_role: Literal["unassigned"] = "unassigned"
    my_hand: str
    bottom_cards: None = None
    bottom_count: Literal[3] = 3
    cards_left: Mapping[str, StrictInt]
    deal_attempt: ev.PhysicalSeat
    first_actor: ev.PhysicalSeat
    actor_seat: ev.PhysicalSeat
    candidate_seat: ev.PhysicalSeat | None
    caller_seat: ev.PhysicalSeat | None
    rob_count: ev.Natural
    legal_actions: tuple[ev.Action, ...]
    is_my_turn: StrictBool
    bid_history: tuple[BidHistory, ...]
    budget: Budget

    @field_validator("cards_left")
    @classmethod
    def freeze_counts(cls, value: Mapping[str, int]) -> Mapping[str, int]:
        """只允许竞叫期三家17张，返回独立不可变字典。"""
        if value != {"0": 17, "1": 17, "2": 17}:
            raise ValueError("竞叫手牌数错误")
        return MappingProxyType(dict(value))

    @field_serializer("cards_left")
    def serialize_counts(self, value: Mapping[str, int]) -> dict[str, int]:
        """输出独立 JSON 对象。"""
        return dict(value)


def _text(hand: tuple[int, ...]) -> str:
    return "".join(RANK_SYMBOLS[card_id_to_rank(CardId(card))] for card in sorted(hand))


def _history(state: BidState) -> tuple[BidHistory, ...]:
    actions = (
        record.typed_payload()
        for record in state.records
        if record.type == "BidActionAccepted"
    )
    return tuple(
        BidHistory.model_validate(
            action.model_dump(
                include={"decision_id", "deal_attempt", "physical_seat", "action"}
            )
        )
        for action in actions
    )


def bid_observation(state: BidState, seat: int, stamp: ev.Stamp) -> BidObservation:
    """投影一席当前手牌，绝不携带 seed、底牌、对手手牌或重生牌组资料。"""
    if type(seat) is not int or seat not in (0, 1, 2):
        raise ValueError("无效物理席")
    budget = budget_at(state, stamp)
    if (
        state.status not in ("ACTIVE", "SUSPENDED")
        or state.hands is None
        or state.phase is None
        or state.actor_seat is None
        or budget is None
    ):
        raise ValueError("竞叫阶段已关闭")
    actions: tuple[ev.Action, ...] = ()
    is_turn = seat == state.actor_seat and state.status == "ACTIVE"
    if is_turn:
        actions = legal_actions(state)
    return BidObservation(
        game_id=state.header.game_id,
        turn_id=state.decision_id,
        phase=state.phase,
        my_seat=seat,
        my_hand=_text(state.hands[seat]),
        cards_left={"0": 17, "1": 17, "2": 17},
        deal_attempt=state.deal_attempt,
        first_actor=(state.header.first_caller + state.deal_attempt) % 3,
        actor_seat=state.actor_seat,
        candidate_seat=state.candidate_seat,
        caller_seat=state.caller_seat,
        rob_count=state.rob_count,
        legal_actions=actions,
        is_my_turn=is_turn,
        bid_history=_history(state),
        budget=budget,
    )


def spectator_view(state: BidState) -> showmatch.FrozenJson:
    """观众可见三家17张；锁定前 bottom=null 是 UI 悬念而非信息论保密。"""
    hands: list[str] = []
    bottom = None
    if state.hands is not None:
        hands = [_text(hand) for hand in state.hands]
    if state.bottom_revealed and state.bottom is not None:
        bottom = _text(state.bottom)
    view: JsonObject = {
        "status": state.status,
        "phase": state.phase,
        "deal_attempt": state.deal_attempt,
        "decision_id": state.decision_id,
        "actor_seat": state.actor_seat,
        "candidate_seat": state.candidate_seat,
        "landlord_physical_seat": state.landlord_physical_seat,
        "hands": list(hands),
        "cards_left": [len(hand) for hand in hands],
        "bottom_cards": bottom,
        "bottom_count": 3,
        "rob_count": state.rob_count,
        "bid_multiplier": 2**state.rob_count,
    }
    return showmatch.freeze_json(view)


def show_result(state: BidState, events: Sequence[Event]) -> ev.Finished | None:
    """仅从真实旧 fold 终局结算；声明、STOPPED 或未出完牌都不是证据。"""
    if state.status == "STOPPED":
        return None
    actual = fold(events)
    result = actual.result
    if (
        actual.created.game_id != state.header.game_id
        or state.engine_to_physical is None
    ):
        raise ValueError("终局身份或映射不符")
    if not isinstance(result, (GameFinished, GameForfeited)):
        raise ValueError("缺少真实 canonical 终局")
    inverse = tuple(state.engine_to_physical.index(seat) for seat in range(3))
    official = result.payload.scores
    physical = tuple(official[engine] for engine in inverse)
    base = dict(
        engine_result_seq=result.seq,
        official_scores_engine=official,
        official_scores_physical=physical,
    )
    if isinstance(result, GameForfeited):
        return ev.Finished.model_validate(
            dict(
                base,
                termination="forfeited",
                show_factors=None,
                show_multiplier=None,
                show_scores=None,
            )
        )
    return _finished_result(state, result, inverse)


def _finished_result(
    state: BidState, result: GameFinished, inverse: tuple[int, ...]
) -> ev.Finished:
    official = result.payload.scores
    physical = tuple(official[engine] for engine in inverse)
    base = dict(
        engine_result_seq=result.seq,
        official_scores_engine=official,
        official_scores_physical=physical,
    )
    payload = result.payload
    factors = ShowFactors(
        payload.bombs, payload.rockets, payload.spring, payload.anti_spring
    )
    multiplier = 2**state.rob_count * core_multiplier(factors)
    return ev.Finished.model_validate(
        dict(
            base,
            termination="finished",
            show_factors=ev.Factors(
                rob_count=state.rob_count,
                bombs=payload.bombs,
                rockets=payload.rockets,
                spring=payload.spring,
                anti_spring=payload.anti_spring,
            ),
            show_multiplier=multiplier,
            show_scores=tuple(score * multiplier for score in physical),
        )
    )


@dataclass(frozen=True)
class CanonicalPlay:
    """预期旧建局事实的独立冻结值；GameRecord 每次访问均重新验证复制。"""

    game_json: str
    events: tuple[GameCreated, Dealt]

    @property
    def game(self) -> GameRecord:
        """返回可交给公开 store API 的新元数据副本。"""
        return GameRecord.model_validate_json(self.game_json)

    @property
    def canonical_digest(self) -> str:
        """完整预期初始 GameRecord/Created/Dealt 的规范摘要。"""
        return showmatch.digest(
            {
                "game": self.game.model_dump(mode="json"),
                "events": [event.model_dump(mode="json") for event in self.events],
            }
        )


def canonical_play(state: BidState, stamp: ev.Stamp) -> CanonicalPlay:
    """把真实参与者及原17张手牌一起映射，只有 engine0 合入底牌并先出。"""
    seats = state.engine_to_physical
    if (
        seats is None
        or state.hands is None
        or state.bottom is None
        or state.deal_id is None
    ):
        raise ValueError("尚未锁定真实地主")
    seat_map = {
        str(engine): state.header.roster[physical].participant_id
        for engine, physical in enumerate(seats)
    }
    game = GameRecord(
        id=state.header.game_id,
        track_id="arena-showmatch-v1",
        deal_id=state.deal_id,
        perm_idx=0,
        seat_map=seat_map,
        status="DEALT",
        started_at=stamp.ts,
    )
    shared = dict(game_id=game.id, ts=stamp.ts, game_clock_ms=stamp.game_clock_ms)
    created = GameCreated.model_validate(
        dict(
            shared,
            seq=0,
            payload={
                "deal_id": game.deal_id,
                "dealset_id": state.header.dealset_id,
                "perm_idx": 0,
                "seat_map": seat_map,
                "rules_version": "r1",
                "rules_config": asdict(RulesConfig()),
                "prompt_version": "showmatch-v1",
            },
        )
    )
    dealt = _canonical_dealt(state, shared, seats)
    fold((created, dealt))
    return CanonicalPlay(game.model_dump_json(), (created, dealt))


def _canonical_dealt(
    state: BidState, shared: dict[str, object], seats: ev.Seats
) -> Dealt:
    if state.hands is None or state.bottom is None:
        raise ValueError("未发牌")
    hands = tuple(state.hands[seat] for seat in seats)
    return Dealt.model_validate(
        dict(
            shared,
            seq=1,
            payload={
                "hands": (
                    tuple(sorted((*hands[0], *state.bottom))),
                    hands[1],
                    hands[2],
                ),
                "bottom": state.bottom,
                "landlord_seat": 0,
            },
        )
    )


def verify_play(
    state: BidState, game: GameRecord | None, events: Sequence[Event]
) -> Literal["not_created", "bridge_unconfirmed", "attached"]:
    """只读核对 Prepared/Attached、DB元数据和真实 fold；从不补写或重建。"""
    if state.prepared is None:
        raise ValueError("缺少 PlayPrepared")
    prepared_record = next(
        record for record in state.records if record.type == "PlayPrepared"
    )
    expected = canonical_play(
        state,
        ev.Stamp(ts=prepared_record.ts, game_clock_ms=prepared_record.game_clock_ms),
    )
    if expected.canonical_digest != state.prepared.canonical_digest:
        raise ValueError("prepared 摘要不是实际 canonical facts")
    if game is None and not events and not state.attached:
        return "not_created"
    if game is None or len(events) < len(expected.events):
        raise ValueError("canonical facts 缺失")
    normalized = game.model_copy(
        update={"status": "DEALT", "result": None, "finished_at": None}
    )
    if normalized != expected.game or tuple(events[:2]) != expected.events:
        raise ValueError("canonical 元数据、牌或席身份冲突")
    actual = fold(events)
    _verify_cache(game, actual.status.value, actual.result)
    if state.status == "FINISHED" and next(
        record.typed_payload()
        for record in reversed(state.records)
        if record.type == "ShowmatchFinished"
    ) != show_result(state, events):
        raise ValueError("终局声明与实际出牌不符")
    if state.attached:
        return "attached"
    return "bridge_unconfirmed"


def _verify_cache(
    game: GameRecord, status: str, result: GameFinished | GameForfeited | None
) -> None:
    payload = None
    finished_at = None
    if result is not None:
        payload, finished_at = result.payload.model_dump(mode="json"), result.ts
    if (game.status, game.result, game.finished_at) != (status, payload, finished_at):
        raise ValueError("canonical 派生缓存与事实不符")


def query_result(state: BidState, seat: int, tool: str, stamp: ev.Stamp) -> JsonObject:
    """投影已计入本次查询的剩余预算；准入和持久化仍由活体边界负责。"""
    budget = budget_at(state, stamp)
    if tool not in ("get_bid_rules", "get_bid_observation"):
        raise ValueError("未知竞叫查询")
    if budget is None or min(budget.time_left_ms, budget.queries_left) == 0:
        raise ValueError("查询预算耗尽")
    if tool == "get_bid_rules":
        return bid_rules()
    observation = bid_observation(state, seat, stamp)
    charged = budget.model_copy(update={"queries_left": budget.queries_left - 1})
    return observation.model_copy(update={"budget": charged}).model_dump(mode="json")
