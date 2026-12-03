"""show 层版本化双阶段 typed 时间轴；不改变旧 Timeline 或 wire。"""

from dataclasses import dataclass
from typing import Annotated, Literal, Self

from pydantic import Field, StrictInt, model_validator

from pkddz.engine import Event, bid_events
from pkddz.show.compile._models import Timeline
from pkddz.store import GameRecord, showmatch

type Natural = Annotated[StrictInt, Field(ge=0)]
type Seats = tuple[
    bid_events.PhysicalSeat, bid_events.PhysicalSeat, bid_events.PhysicalSeat
]


class BidSource(showmatch.ShowModel):
    """独立竞叫事实引用，绝不冒充旧 Event.seq。"""

    stream: Literal["bid"] = "bid"
    seq: Natural


class BidAction(showmatch.ShowModel):
    """只显示已接受动作，不含模型自由解释。"""

    physical_seat: bid_events.PhysicalSeat
    action: bid_events.Action


class BidOverlay(showmatch.ShowModel):
    """观众三明手、锁前底牌悬念；字段来自真实S1 spectator投影。"""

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
    bottom_count: Annotated[StrictInt, Field(ge=3, le=3)] = 3
    rob_count: Annotated[StrictInt, Field(ge=0, le=3)]
    bid_multiplier: Annotated[StrictInt, Field(ge=1)]
    last_bid: BidAction | None

    @model_validator(mode="after")
    def consistent(self) -> Self:
        """锁前底牌必须null，张数和抢倍率不能从UI猜测。"""
        if self.cards_left != tuple(len(hand) for hand in self.hands):
            raise ValueError("竞叫手牌张数冲突")
        if self.landlord_physical_seat is None and self.bottom_cards is not None:
            raise ValueError("锁前底牌必须隐藏")
        if self.bid_multiplier != 2**self.rob_count:
            raise ValueError("竞叫倍率冲突")
        return self


class BidClip(showmatch.ShowModel):
    """新bid轨道的严格片段，不塞入旧Clip联合。"""

    id: str
    source: BidSource
    track: Literal["bid.overlay", "bid.action"]
    start_ms: Natural
    duration_ms: Natural
    payload: BidOverlay | BidAction

    @model_validator(mode="after")
    def discriminated(self) -> Self:
        """轨道和payload必须一致，防止宽联合接受错形状。"""
        if (self.track == "bid.overlay") != isinstance(self.payload, BidOverlay):
            raise ValueError("bid track/payload冲突")
        return self


class BidSegment(showmatch.ShowModel):
    """从0开始的物理席竞叫片段。"""

    kind: Literal["bid"] = "bid"
    start_ms: Annotated[StrictInt, Field(ge=0, le=0)] = 0
    duration_ms: Natural
    clips: tuple[BidClip, ...]

    @model_validator(mode="after")
    def covered(self) -> Self:
        """overlay覆盖整个段；同端点只保留最终快照。"""
        overlay = tuple(clip for clip in self.clips if clip.track == "bid.overlay")
        cursor, previous = 0, -1
        for clip in overlay:
            if clip.start_ms != cursor or clip.start_ms <= previous:
                raise ValueError("bid overlay不连续")
            previous = clip.start_ms
            cursor += clip.duration_ms
        if not overlay or cursor != self.duration_ms:
            raise ValueError("bid overlay缺失")
        if any(
            clip.start_ms + clip.duration_ms > self.duration_ms for clip in self.clips
        ):
            raise ValueError("bid片段越界")
        return self


class PlaySegment(showmatch.ShowModel):
    """旧canonical时间轴局部从0起，映射只在新投影消费。"""

    kind: Literal["play"] = "play"
    start_ms: Natural
    duration_ms: Natural
    engine_to_physical: Seats
    timeline: Timeline

    @model_validator(mode="after")
    def consistent(self) -> Self:
        """只接受双射及原时间轴的真实时长。"""
        if (
            set(self.engine_to_physical) != {0, 1, 2}
            or self.duration_ms != self.timeline.duration_ms
        ):
            raise ValueError("play映射或时长冲突")
        return self


class ShowmatchTimeline(showmatch.ShowModel):
    """S2 Python为权威typed源码，S3再生成新机器Schema与web消费者。"""

    format: Literal["pkddz-showmatch-timeline/v1"] = "pkddz-showmatch-timeline/v1"
    game_id: str
    mode_id: Literal["happy-call-rob/v1"] = "happy-call-rob/v1"
    rev: Annotated[StrictInt, Field(ge=1)] = 1
    duration_ms: Natural
    roster: tuple[bid_events.RosterSeat, bid_events.RosterSeat, bid_events.RosterSeat]
    segments: Annotated[
        tuple[Annotated[BidSegment | PlaySegment, Field(discriminator="kind")], ...],
        Field(min_length=1, max_length=2),
    ]

    @model_validator(mode="after")
    def ordered(self) -> Self:
        """bid唯一在前、play可选相邻，roster始终是物理席。"""
        if tuple(item.physical_seat for item in self.roster) != (0, 1, 2):
            raise ValueError("roster物理顺序错误")
        cursor = 0
        for index, segment in enumerate(self.segments):
            expected = "bid"
            if index:
                expected = "play"
            if segment.kind != expected or segment.start_ms != cursor:
                raise ValueError("showmatch段顺序冲突")
            cursor += segment.duration_ms
        if cursor != self.duration_ms:
            raise ValueError("showmatch总时长冲突")
        return self


@dataclass(frozen=True)
class ShowmatchCompileInput:
    """真实双流前缀和DB元数据；roster只从Header派生。"""

    journal: showmatch.Journal
    game: GameRecord | None
    events: tuple[Event, ...]
