"""server 层 showmatch 独立 typed API；没有真人能力或旧 wire 扩展。"""

from typing import Annotated, Literal

from pydantic import Field, StrictBool, StrictInt, StrictStr

from pkddz.engine import Event, bid_events
from pkddz.server.arena.arena_config import DEFAULT_PLAYERS, Players, SeatKind
from pkddz.server.roles.seat_roles import RoleLabel, Roles
from pkddz.show import DramaCue, ShowmatchTimeline
from pkddz.store import GameRecord, JsonObject, LlmCall, showmatch

type SessionStatus = Literal[
    "running", "paused", "finished", "stopped", "error", "history_readonly"
]
type ControlAction = Literal["pause", "resume", "stop"]
type Natural = Annotated[StrictInt, Field(ge=0)]
type Amount = Annotated[StrictStr, Field(pattern=r"^(0|[1-9][0-9]*)(\.[0-9]+)?$")]
type Mapping = tuple[
    bid_events.PhysicalSeat, bid_events.PhysicalSeat, bid_events.PhysicalSeat
]
type Roster = tuple[bid_events.RosterSeat, bid_events.RosterSeat, bid_events.RosterSeat]


class ShowmatchCreate(showmatch.ShowModel):
    """仅三种已批准 AI/Bot，客户端只能降低 cap。"""

    mode_id: Literal["happy-call-rob/v1"] = "happy-call-rob/v1"
    players: Players = DEFAULT_PLAYERS
    roles: Roles | None = None
    cost_cap_usd: StrictStr | None = None


class ShowmatchCursor(showmatch.ShowModel):
    """双流游标互不混用，不把 journal seq 塞入旧 Event。"""

    journal_seq: Natural
    engine_seq: Natural | None


class ShowmatchStatus(showmatch.ShowModel):
    """一局的最小控制回执；没有活局时服务封套 active=null。"""

    game_id: str
    mode_id: Literal["happy-call-rob/v1"] = "happy-call-rob/v1"
    status: SessionStatus
    cursor: ShowmatchCursor | None


class BidActionView(showmatch.ShowModel):
    """公开已接受动作，API不引入show私有叶依赖。"""

    physical_seat: bid_events.PhysicalSeat
    action: bid_events.Action


class BidOverlayView(showmatch.ShowModel):
    """与typed时间轴同字段的严格API封套；没有Header或审计。"""

    status: Literal[
        "CREATED", "ACTIVE", "SUSPENDED", "LOCKED", "PLAYING", "FINISHED", "STOPPED"
    ]
    phase: bid_events.Phase | None
    deal_attempt: bid_events.PhysicalSeat
    decision_id: Natural
    actor_seat: bid_events.PhysicalSeat | None
    candidate_seat: bid_events.PhysicalSeat | None
    landlord_physical_seat: bid_events.PhysicalSeat | None
    hands: tuple[str, str, str]
    cards_left: tuple[Natural, Natural, Natural]
    bottom_cards: str | None
    bottom_count: Annotated[StrictInt, Field(ge=3, le=3)]
    rob_count: Annotated[StrictInt, Field(ge=0, le=3)]
    bid_multiplier: Annotated[StrictInt, Field(ge=1)]
    last_bid: BidActionView | None


class ShowmatchLive(ShowmatchStatus):
    """公开观战封套；不含 Header、seed 或任何 SDK 审计。"""

    format: Literal["pkddz-showmatch-live/v1"] = "pkddz-showmatch-live/v1"
    phase: Literal["bid", "play", "ended"]
    roster: Roster
    landlord_physical_seat: bid_events.PhysicalSeat | None
    engine_to_physical: Mapping | None
    bid_view: BidOverlayView | None
    play_view: JsonObject | None
    timeline: ShowmatchTimeline | None
    calls: Natural
    cost_usd: Amount | None
    reserved_usd: Amount
    game_cap_usd: Amount
    total_cap_usd: Amount
    spent_usd: Amount | None
    budget_limit_enabled: StrictBool = True
    spending_blocked: StrictBool
    configured_players: tuple[SeatKind, ...] = ()
    thinking_physical_seat: bid_events.PhysicalSeat | None
    error: str | None
    drama_cues: tuple[DramaCue, ...] = ()
    role_labels: tuple[RoleLabel, RoleLabel, RoleLabel] | None = None


class CanonicalArchive(showmatch.ShowModel):
    """仅裁判认证出口读取真实只读 SQLite 前缀。"""

    game: GameRecord
    events: tuple[Event, ...]
    llm_calls: tuple[LlmCall, ...]


class ShowmatchArchive(showmatch.ShowModel):
    """私有 Header 和审计只有此独立 archive 出口。"""

    format: Literal["pkddz-showmatch-archive/v1"] = "pkddz-showmatch-archive/v1"
    journal: showmatch.Journal
    canonical_play: CanonicalArchive | None
