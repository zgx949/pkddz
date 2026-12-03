from dataclasses import asdict

import pytest
from tests.agents.tooling.tool_support import initial_events
from tests.show.showmatch_fixtures import BidTable
from tests.show.test_timeline_speech import action

from pkddz.agents.performance import banter
from pkddz.engine import Seat
from pkddz.server.runtime.public_banter import PublicBanter
from pkddz.store import showmatch


def public_event(index, *, taunt="公开垃圾话", reason="OS_PRIVATE_PROBE"):
    event = action(taunt, seat=Seat(index % 3))
    payload = event.payload.model_copy(update={"reason": reason})
    return event.model_copy(update={"seq": index + 3, "payload": payload})


def test_memory_deduplicates_bounds_and_excludes_private_state():
    memory = PublicBanter()
    events = [public_event(index) for index in range(8)]
    dealt = initial_events()[1]
    private = dealt.payload.model_copy(update={"hands": "HAND_PRIVATE_PROBE"})
    inputs = [dealt.model_copy(update={"payload": private}), *events]
    messages = memory.playing(inputs)
    assert messages == memory.playing(inputs)
    assert len(memory.recent_taunts) == 4
    assert banter.request_taunts(messages) == tuple(memory.recent_taunts)
    assert "OS_PRIVATE_PROBE" not in str(messages)
    assert "HAND_PRIVATE_PROBE" not in str(messages)
    assert set(asdict(memory.recent_taunts[0])) == {
        "physical_seat",
        "persona_name",
        "action",
        "text",
    }


@pytest.mark.parametrize("mapping", [(2, 0, 1), (1, 2, 0), (0, 1, 2)])
def test_memory_rotates_to_physical_seats_and_ignores_unspoken_reasons(mapping):
    memory = PublicBanter()
    events = [public_event(index) for index in range(3)]
    messages = memory.playing(events, mapping)
    records = banter.request_taunts(messages)
    assert tuple(item.physical_seat for item in records) == mapping
    assert all(
        item.persona_name == banter.PERSONAS[item.physical_seat].name
        for item in records
    )
    memory.playing([public_event(3, taunt=None)], mapping)
    assert tuple(memory.recent_taunts) == records


async def test_accepted_bid_action_empty_speech_carries_into_play(tmp_path):
    table = BidTable(tmp_path / "bid.json")
    try:
        seat = table.game.state.actor_seat
        await table.execute("submit_bid", {"action": "call"})
        private = table.owner.journal.records[-1].model_copy(
            update={
                "seq": table.owner.journal.records[-1].seq + 1,
                "type": "BidCallAudited",
                "payload": showmatch.freeze_json(
                    {"reason": "OS_PRIVATE_PROBE", "hands": "HAND_PRIVATE_PROBE"}
                ),
            }
        )
        memory = PublicBanter()
        bidding = memory.bidding((*table.owner.journal.records, private))
        records = banter.request_taunts(bidding)
        assert len(records) == 1 and records[0].physical_seat == seat
        assert records[0].action == "叫地主" and records[0].text == ""
        playing = memory.playing([public_event(0)], (2, 0, 1))
        records = banter.request_taunts(playing)
        assert records[0].action == "叫地主"
        assert records[1].physical_seat == 2 and records[1].text == "公开垃圾话"
        assert "OS_PRIVATE_PROBE" not in str(playing)
        assert "OS_PRIVATE_PROBE" not in str(bidding)
        assert "HAND_PRIVATE_PROBE" not in str((bidding, playing))
    finally:
        table.close()
