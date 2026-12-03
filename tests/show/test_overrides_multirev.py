import hashlib
import json
import sqlite3
from contextlib import closing

import pytest
from pydantic import TypeAdapter
from timeline_fixtures import FakeProvider, find, game, seats

from pkddz.engine import Event
from pkddz.server import Overrides as RefereeOverrides
from pkddz.server import RefereeError
from pkddz.server.director.referee_timeline import RefereeTimeline
from pkddz.show import Overrides, TimelineError, apply_overrides, compile_timeline
from pkddz.store import (
    GameRecord,
    append_events,
    create_game,
    open_database,
    read_events,
)

EVENTS = TypeAdapter(list[Event])


def document(base_rev, edits=()):
    return Overrides.model_validate({"base_rev": base_rev, "edits": edits})


def six_edits():
    return (
        {"event_seq": 2, "op": "set_think_ms", "duration_ms": 2500},
        {"event_seq": 3, "op": "set_camera", "preset": "top"},
        {"event_seq": 3, "op": "set_taunt", "text": "新台词"},
        {"event_seq": 3, "op": "slowmo", "rate": 0.5},
        {"event_seq": 3, "op": "insert_pause", "after": True, "duration_ms": 4000},
        {"event_seq": 3, "op": "add_marker", "label": "old"},
    )


def event_bytes(events):
    return b"\n".join(item.model_dump_json().encode() for item in events)


class IntSubclass(int):
    """验证代次仅接受精确 int，不能通过继承混入其他类型。"""


@pytest.mark.parametrize(
    "expected", [0, -1, True, False, 1.0, "1", None, IntSubclass(1)]
)
async def test_invalid_expected_base_rejected_before_any_tts(expected):
    provider = FakeProvider([])
    with pytest.raises(TimelineError, match="expected_base_rev"):
        await apply_overrides(
            game(), seats(), provider, document(1), expected_base_rev=expected
        )
    assert provider.calls == []


@pytest.mark.parametrize(("base", "expected"), [(2, 1), (1, 2), (3, 2)])
async def test_mismatched_generation_rejected_before_any_tts(base, expected):
    provider = FakeProvider([])
    with pytest.raises(TimelineError, match="base_rev"):
        await apply_overrides(
            game(), seats(), provider, document(base), expected_base_rev=expected
        )
    assert provider.calls == []


@pytest.mark.parametrize(
    "target",
    [
        {"event_seq": 100, "op": "add_marker", "label": "missing"},
        {"event_seq": 2, "op": "set_taunt", "text": "wrong event"},
        {"event_seq": 3, "op": "set_think_ms", "duration_ms": 1},
    ],
)
async def test_later_invalid_target_rejected_before_any_tts(target):
    provider = FakeProvider([])
    edits = ({"event_seq": 3, "op": "set_taunt", "text": "valid first"}, target)
    with pytest.raises(TimelineError):
        await apply_overrides(
            game(), seats(), provider, document(2, edits), expected_base_rev=2
        )
    assert provider.calls == []


async def test_complete_replacement_from_original_events_does_not_stack_generations():
    events = game()
    before = event_bytes(events)
    provider = FakeProvider([])
    base = await compile_timeline(events, seats(), provider)
    first = await apply_overrides(events, seats(), provider, document(1, six_edits()))
    second_document = document(
        2, ({"event_seq": 3, "op": "add_marker", "label": "new"},)
    )
    second = await apply_overrides(
        events, seats(), provider, second_document, expected_base_rev=2
    )
    replay = await apply_overrides(
        events, seats(), provider, second_document, expected_base_rev=2
    )
    assert (base.rev, first.rev, second.rev) == (1, 2, 3)
    assert first.duration_ms == 21999
    assert second.duration_ms == base.duration_ms == 13598
    assert second.clips == base.clips
    assert [marker.label for marker in second.markers] == ["new"]
    assert find(second, 3, "subtitle").payload["text"] == "三"
    assert replay == second
    assert event_bytes(events) == before
    assert (
        hashlib.sha256(event_bytes(events)).digest() == hashlib.sha256(before).digest()
    )


def seed_database(path):
    with closing(open_database(path)) as connection:
        create_game(
            connection,
            GameRecord(
                id="timeline",
                track_id="track",
                deal_id="deal",
                perm_idx=0,
                seat_map={"0": "a", "1": "b", "2": "c"},
            ),
        )
        append_events(
            connection, "timeline", [item.model_dump(mode="json") for item in game()]
        )


def raw_events(path):
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as connection:
        connection.text_factory = bytes
        return connection.execute(
            "SELECT game_id,seq,type,payload_json,ts,game_clock_ms "
            "FROM events ORDER BY game_id,seq"
        ).fetchall()


class PublicTimelineSource:
    """测试装配：真实 SQLite 事件 + 公开 show 重编译，不改输出 rev。"""

    def __init__(self, database):
        """绑定仅本测试拥有的库与确定性 TTS。"""
        self.database = database
        self.provider = FakeProvider([])
        self.bases = []

    async def read(self, game_id, overrides):
        """每次重读原事实；覆盖总是完整替换。"""
        with closing(open_database(self.database)) as connection:
            events = EVENTS.validate_python(read_events(connection, game_id))
        if overrides is None:
            self.bases.append(None)
            result = await compile_timeline(events, seats(), self.provider)
        else:
            self.bases.append(overrides.base_rev)
            result = await apply_overrides(
                events,
                seats(),
                self.provider,
                Overrides.model_validate(overrides.model_dump(mode="json")),
                expected_base_rev=overrides.base_rev,
            )
        return result.model_dump(mode="json")


async def test_real_referee_timeline_publishes_2_then_3_and_stale_base1_conflicts(
    tmp_path,
):
    database = tmp_path / "facts.sqlite3"
    seed_database(database)
    original = raw_events(database)
    source = PublicTimelineSource(database)
    base = await source.read("timeline", None)
    referee = RefereeTimeline(source, tmp_path)
    first = RefereeOverrides.model_validate(document(1, six_edits()).model_dump())
    assert await referee.save("timeline", first) == {"rev": 2}
    assert (await referee.read("timeline"))["rev"] == 2
    path = tmp_path / "timeline.json"
    assert json.loads(path.read_bytes())["base_rev"] == 1
    second = RefereeOverrides.model_validate(document(2).model_dump())
    assert await referee.save("timeline", second) == {"rev": 3}
    current = await referee.read("timeline")
    assert current["rev"] == 3
    assert current["clips"] == base["clips"]
    assert current["duration_ms"] == base["duration_ms"]
    assert current["markers"] == base["markers"]
    published = path.read_bytes()
    assert json.loads(published) == {"base_rev": 2, "edits": []}
    before_reads = len(source.bases)
    with pytest.raises(RefereeError) as error:
        await referee.save("timeline", first)
    assert error.value.status == 409
    assert source.bases[before_reads:] == [2]
    assert path.read_bytes() == published
    assert raw_events(database) == original
