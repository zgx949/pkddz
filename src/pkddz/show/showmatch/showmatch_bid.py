"""show 层竞叫记录→物理席片段；规则与观测全部委托S1。"""

from pydantic import TypeAdapter

from pkddz.engine import bid_events, bid_observation, bid_reducer, bid_state
from pkddz.show.showmatch.showmatch_models import (
    BidAction,
    BidClip,
    BidOverlay,
    BidSegment,
    BidSource,
)
from pkddz.store import JsonObject, showmatch

_OBJECT = TypeAdapter(JsonObject)
_DURATIONS = {
    "ShowmatchCreated": 200,
    "BidDealStarted": 600,
    "BidDecisionOpened": 300,
    "BidActionAccepted": 600,
    "BidLandlordLocked": 800,
    "BidDealVoided": 400,
}


def compile_bid(journal: showmatch.Journal) -> BidSegment:
    """每个快照从真实前缀fold，审计/暂停墙钟不伪造显示动作。"""
    points: dict[int, tuple[bid_events.BidRecord, BidOverlay]] = {}
    actions: list[BidClip] = []
    state, cursor = None, 0
    for raw in journal.records:
        state = bid_reducer.apply_bid(state, raw)
        record = state.records[-1]
        points[cursor] = (record, overlay(state))
        duration = _DURATIONS.get(record.type, 0)
        actions.extend(_actions(record, cursor, duration))
        cursor += duration
    positions = tuple(points)
    clips = [
        _overlay_clip(points, positions, index, cursor)
        for index in range(len(positions))
    ]
    return BidSegment(
        duration_ms=cursor, clips=tuple(sorted((*clips, *actions), key=_order))
    )


def overlay(state: bid_state.BidState) -> BidOverlay:
    """S1三手明牌/底牌null原投影，加最后一次已接受动作。"""
    raw = _OBJECT.validate_python(
        showmatch.thaw_json(bid_observation.spectator_view(state))
    )
    if not raw["hands"]:
        raw["hands"], raw["cards_left"] = ["", "", ""], [0, 0, 0]
    last = _last_bid(state)
    raw["last_bid"] = None
    if last is not None:
        raw["last_bid"] = last.model_dump(mode="json")
    return BidOverlay.model_validate(raw)


def _last_bid(state: bid_state.BidState) -> BidAction | None:
    for record in reversed(state.records):
        if record.type == "BidActionAccepted":
            payload = record.typed_payload()
            if isinstance(payload, bid_events.ActionAccepted):
                return BidAction(
                    physical_seat=payload.physical_seat, action=payload.action
                )
    return None


def _actions(
    record: bid_events.BidRecord, cursor: int, duration: int
) -> tuple[BidClip, ...]:
    payload = record.typed_payload()
    if not isinstance(payload, bid_events.ActionAccepted):
        return ()
    return (
        BidClip(
            id=f"b{record.seq}:action",
            source=BidSource(seq=record.seq),
            track="bid.action",
            start_ms=cursor,
            duration_ms=duration,
            payload=BidAction(
                physical_seat=payload.physical_seat, action=payload.action
            ),
        ),
    )


def _overlay_clip(
    points: dict[int, tuple[bid_events.BidRecord, BidOverlay]],
    positions: tuple[int, ...],
    index: int,
    end: int,
) -> BidClip:
    start = positions[index]
    after = end
    if index + 1 < len(positions):
        after = positions[index + 1]
    record, view = points[start]
    return BidClip(
        id=f"b{record.seq}:overlay",
        source=BidSource(seq=record.seq),
        track="bid.overlay",
        start_ms=start,
        duration_ms=after - start,
        payload=view,
    )


def _order(clip: BidClip) -> tuple[int, int, str]:
    return clip.start_ms, clip.source.seq, clip.track
