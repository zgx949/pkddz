import asyncio
from contextlib import closing
from dataclasses import replace

import httpx2
import pytest
from tests.server.director.referee_fault_support import (
    Frames,
    add_game,
    asgi_socket,
    raw_events,
)
from tests.server.director.referee_support import AUTH, ControlFixture, event, harness

from pkddz.server.app import create_app
from pkddz.server.director.referee_models import RefereeError
from pkddz.server.http.ws import Role, SyncIdentity
from pkddz.store import append_events, open_database, transaction


@pytest.fixture
def setup(tmp_path):
    return harness(tmp_path)


def tool_event(sequence, game_id="g_test"):
    return event(
        "ToolCalled",
        {
            "turn_id": 1,
            "seat": 0,
            "tool": "get_observation",
            "args": {},
            "ok": True,
            "ms": 0,
        },
        sequence,
    ).model_copy(update={"game_id": game_id})


def commit(database, events):
    with closing(open_database(database)) as connection:
        append_events(
            connection,
            events[0].game_id,
            [item.model_dump(mode="json") for item in events],
        )


async def director(hub):
    frames = Frames()
    socket = asgi_socket(frames.send)
    await hub.join(socket, SyncIdentity(Role.DIRECTOR))
    return frames


@pytest.mark.asyncio
async def test_external_notice_order_conflicts_and_new_seq(
    setup,
):
    app = create_app(setup.config)
    hub = app.state.sync_hub
    frames = await director(hub)
    third, fourth = tool_event(3), tool_event(4)
    commit(setup.config.referee.database, [third, fourth])
    await hub.publish_event(fourth)
    await hub.publish_event(third)
    await hub.publish_event(fourth)
    wrong = third.model_copy(update={"ts": "2026-11-28T01:00:00Z"})
    with pytest.raises(RefereeError, match="committed facts"):
        await hub.publish_event(wrong)
    fifth = tool_event(5)
    commit(setup.config.referee.database, [fifth])
    await hub.publish_event(fifth)
    assert [item["event"]["seq"] for item in frames.messages] == [3, 4, 5]


@pytest.mark.asyncio
async def test_identical_seq_in_distinct_games_is_not_dropped(setup):
    add_game(setup.config.referee.database, "other")
    app = create_app(setup.config)
    hub = app.state.sync_hub
    frames = await director(hub)
    first, other = tool_event(3), tool_event(3, "other")
    commit(setup.config.referee.database, [first])
    commit(setup.config.referee.database, [other])
    await asyncio.gather(
        hub.publish_event(first),
        hub.publish_event(other),
        hub.publish_event(first),
        hub.publish_event(other),
    )
    assert [(item["game_id"], item["event"]["seq"]) for item in frames.messages] == [
        ("g_test", 3),
        ("other", 3),
    ]


class GatedControl:
    """门控外部提交与真实控制交错，不改变控制 wire 或数据库事务。"""

    def __init__(self, database):
        """绑定真实控制与无实际时间等待的异步门。"""
        self.actual = ControlFixture(database)
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def __call__(self, game_id, action):
        """控制前让另一个真实引擎提交先完成。"""
        self.entered.set()
        await self.release.wait()
        return await self.actual(game_id, action)


@pytest.mark.asyncio
async def test_external_commit_and_two_control_publishers_share_one_cursor(setup):
    control = GatedControl(setup.config.referee.database)
    config = replace(
        setup.config, referee=replace(setup.config.referee, control=control)
    )
    app = create_app(config)
    hub = app.state.sync_hub
    first, second = await director(hub), await director(hub)
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://localhost"
    ) as client:
        request = asyncio.create_task(
            client.post("/referee/games/g_test/suspend", headers=AUTH)
        )
        await asyncio.wait_for(control.entered.wait(), 1)
        external = tool_event(3)
        commit(config.referee.database, [external])
        await hub.publish_event(external)
        control.release.set()
        assert (await asyncio.wait_for(request, 1)).status_code == 200
        assert (
            await client.post("/referee/games/g_test/suspend", headers=AUTH)
        ).status_code == 200
    assert first.messages == second.messages
    assert [item["event"]["seq"] for item in first.messages] == [3, 4]


@pytest.mark.asyncio
async def test_rolled_back_external_event_is_rejected_then_real_same_seq_publishes(
    setup,
):
    hub = create_app(setup.config).state.sync_hub
    frames = await director(hub)
    candidate = tool_event(3)
    before = raw_events(setup.config.referee.database)
    with (
        closing(open_database(setup.config.referee.database)) as connection,
        pytest.raises(RefereeError),
        transaction(connection),
    ):
        append_events(connection, "g_test", [candidate.model_dump(mode="json")])
        raise RefereeError(503, "rollback")
    with pytest.raises(RefereeError):
        await hub.publish_event(candidate)
    assert frames.messages == [] and raw_events(setup.config.referee.database) == before
    commit(setup.config.referee.database, [candidate])
    await hub.publish_event(candidate)
    assert [item["event"]["seq"] for item in frames.messages] == [3]


@pytest.mark.asyncio
async def test_request_cancellation_does_not_truncate_committed_fanout(setup):
    hub = create_app(setup.config).state.sync_hub
    entered, release = asyncio.Event(), asyncio.Event()
    slow, healthy = Frames(), Frames()

    async def gated_send(frame):
        if frame["type"] == "websocket.send":
            entered.set()
            await release.wait()
        await slow.send(frame)

    await hub.join(asgi_socket(gated_send), SyncIdentity(Role.DIRECTOR))
    await hub.join(asgi_socket(healthy.send), SyncIdentity(Role.DIRECTOR))
    third, fourth = tool_event(3), tool_event(4)
    commit(setup.config.referee.database, [third, fourth])
    publishing = asyncio.create_task(hub.publish_event(third))
    await asyncio.wait_for(entered.wait(), 1)
    publishing.cancel()
    with pytest.raises(asyncio.CancelledError):
        await publishing
    release.set()
    await asyncio.wait_for(hub.publish_event(fourth), 1)
    assert slow.messages == healthy.messages
    assert [item["event"]["seq"] for item in healthy.messages] == [3, 4]
