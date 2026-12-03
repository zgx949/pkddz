"""Runtime-only public memory from accepted facts; never copy OS or hands."""

from collections import deque
from collections.abc import Sequence

from pkddz.agents import banter
from pkddz.engine import ActionPlayed, Event, bid_events
from pkddz.store import JsonObject, showmatch


class PublicBanter:
    """One bounded table buffer shared across bidding and rotated play seats."""

    def __init__(self, names: tuple[str, ...] = ()) -> None:
        """Only public summaries and separate stream cursors survive a decision."""
        self.recent_taunts: deque[banter.PublicTaunt] = deque(
            maxlen=banter.HISTORY_LIMIT
        )
        self.names = names
        self.play_seq = -1
        self.bid_seq = -1

    def bidding(self, records: Sequence[showmatch.Record]) -> tuple[JsonObject, ...]:
        """Accepted bid actions are public; frozen bidding has no spoken taunt."""
        for record in records:
            if record.seq <= self.bid_seq:
                continue
            if record.type == "BidActionAccepted":
                payload = bid_events.parse_record(record).typed_payload()
                if isinstance(payload, bid_events.ActionAccepted):
                    self.recent_taunts.append(
                        banter.public_taunt(
                            payload.physical_seat,
                            payload.action,
                            name=self._name(payload.physical_seat),
                        )
                    )
            self.bid_seq = record.seq
        return banter.public_messages(tuple(self.recent_taunts), bidding=True)

    def playing(
        self, events: Sequence[Event], mapping: Sequence[int] = (0, 1, 2)
    ) -> tuple[JsonObject, ...]:
        """Explicit physical mapping applies only to accepted play events."""
        if tuple(sorted(mapping)) != (0, 1, 2):
            raise ValueError("Invalid physical mapping")
        for event in events:
            if event.seq <= self.play_seq:
                continue
            if isinstance(event, ActionPlayed) and event.payload.taunt:
                self.recent_taunts.append(
                    banter.public_taunt(
                        mapping[int(event.payload.seat)],
                        event.payload.move.kind,
                        event.payload.taunt,
                        name=self._name(mapping[int(event.payload.seat)]),
                    )
                )
            self.play_seq = event.seq
        return banter.public_messages(tuple(self.recent_taunts))

    def _name(self, seat: int) -> str | None:
        if self.names:
            return self.names[seat]
        return None
