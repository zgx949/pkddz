"""B1 真实本机 HTTP/导演 WS：逐提交新seq、重放回滚零推送及失败后追平。"""

import asyncio
import json
import sqlite3
from contextlib import closing

import httpx2
import pytest
from tests.agents.tooling.tool_support import Accounts, Clock, initial_events
from tests.server.http.player_support import loopback
from tests.server.runtime.runtime_support import RuntimeHarness
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosedOK

from pkddz.engine import GameEngine, Seat
from pkddz.server import create_app
from pkddz.store import open_database, read_events


def director_url(url):
    return url.replace("http://", "ws://") + "/ws/sync?role=director"


def referee_auth(instance):
    return {"Authorization": f"Bearer {instance.config.auth.token}"}


async def receive_sequences(socket, count):
    values = []
    for _ in range(count):
        message = json.loads(await asyncio.wait_for(socket.recv(), 2))
        assert message["type"] == "event"
        values.append(message["event"]["seq"])
    return values


async def assert_no_extra_after_close(socket):
    await socket.close()
    with pytest.raises(ConnectionClosedOK):
        await socket.recv()


async def test_all_actual_writers_push_sql_committed_new_sequences_once(tmp_path):
    instance = RuntimeHarness(tmp_path, events=initial_events()[:2])
    try:
        async with (
            loopback(instance) as url,
            connect(
                director_url(url), additional_headers=referee_auth(instance), proxy=None
            ) as director,
            connect(
                director_url(url), additional_headers=referee_auth(instance), proxy=None
            ) as second,
            httpx2.AsyncClient(
                base_url=url, headers=instance.auth(), trust_env=False
            ) as client,
        ):
            game = instance.registry.game("game")
            await game.start()
            await client.post("/player/tools/get_rules", json={})
            await client.post("/player/tools/submit_action", json={"cards": "3"})
            args = {"turn_id": 1, "request_id": "reject", "cards": "?"}
            first = (await client.post("/player/tools/submit_action", json=args)).json()
            assert (
                await client.post("/player/tools/submit_action", json=args)
            ).json() == {**first, "duplicate": True}
            await control_cycle(client, instance)
            await game.engine.fault(1, Seat.LANDLORD, "timeout")
            await game.engine.drain_notifications()
            stored = read_events(instance.registry.database.connection, "game")
            expected = list(range(2, len(stored)))
            assert await receive_sequences(director, len(expected)) == expected
            assert await receive_sequences(second, len(expected)) == expected
            await assert_no_extra_after_close(director)
            await assert_no_extra_after_close(second)
    finally:
        await instance.close()


async def control_cycle(client, instance):
    auth = referee_auth(instance)
    path = "/referee/games/game/"
    assert (await client.post(path + "suspend", headers=auth)).status_code == 200
    assert (await client.post(path + "suspend", headers=auth)).status_code == 200
    assert (await client.post(path + "resume", headers=auth)).status_code == 200
    assert (await client.post(path + "resume", headers=auth)).status_code == 200


async def test_sql_rollback_is_invisible_to_real_director_ws(tmp_path):
    instance = RuntimeHarness(tmp_path)
    try:
        async with (
            loopback(instance) as url,
            connect(
                director_url(url), additional_headers=referee_auth(instance), proxy=None
            ) as director,
        ):
            connection = instance.registry.database.connection
            game = instance.registry.game("game")
            connection.execute(
                "CREATE TRIGGER fail_cache BEFORE UPDATE ON games "
                "BEGIN SELECT RAISE(ABORT, 'rollback'); END"
            )
            with pytest.raises(sqlite3.IntegrityError):
                await game.engine.suspend(1, "manual", "rollback")
            connection.execute("DROP TRIGGER fail_cache")
            await instance.registry.suspend_manual("game")
            assert await receive_sequences(director, 1) == [3]
            assert len(read_events(connection, "game")) == 4
            await assert_no_extra_after_close(director)
    finally:
        await instance.close()


async def test_first_await_cancellation_still_pushes_to_real_director(tmp_path):
    instance = RuntimeHarness(tmp_path)
    try:
        async with (
            loopback(instance) as url,
            connect(
                director_url(url), additional_headers=referee_auth(instance), proxy=None
            ) as director,
        ):
            game = instance.registry.game("game")

            async def caller():
                await game.engine.suspend(1, "manual", "hold")
                asyncio.current_task().cancel()
                await asyncio.Event().wait()

            task = asyncio.create_task(caller())
            with pytest.raises(asyncio.CancelledError):
                await task
            await game.engine.drain_notifications()
            assert await receive_sequences(director, 1) == [3]
            await game.engine.resume(1)
            await game.engine.drain_notifications()
            assert await receive_sequences(director, 1) == [4]
            await assert_no_extra_after_close(director)
    finally:
        await instance.close()


async def test_notification_failure_keeps_sql_and_event_journal_catches_up(tmp_path):
    instance = RuntimeHarness(tmp_path)
    # 本测试只使用一个独立引擎验证 hook；registry 不提供该局工具或控制。
    await instance.close()
    instance.app = create_app(instance.config)
    accounts = Accounts(Clock())
    failed = asyncio.Event()

    async def notification(state, events):
        with closing(open_database(instance.path)) as observer:
            assert (
                read_events(observer, "game")[events[-1].seq]["type"] == events[-1].type
            )
        if events[0].seq == 3:
            failed.set()
            raise RuntimeError("sk-secret-should-not-leak")
        await instance.app.state.sync_hub.publish_committed(state)

    with closing(open_database(instance.path)) as connection:
        engine = GameEngine(
            connection, "game", accounts.context, after_commit=notification
        )
        async with loopback(instance) as url:
            async with connect(
                director_url(url), additional_headers=referee_auth(instance), proxy=None
            ) as director:
                await engine.suspend(1, "manual", "hold")
                await failed.wait()
                await engine.drain_notifications()
                assert read_events(connection, "game")[-1]["type"] == "TurnSuspended"
                await engine.resume(1)
                await engine.drain_notifications()
                assert await receive_sequences(director, 2) == [3, 4]
                await instance.app.state.sync_hub.publish_committed(engine.state)
                await assert_no_extra_after_close(director)
            await reconnect_then_commit(instance, engine, url)


async def reconnect_then_commit(instance, engine, url):
    async with (
        connect(
            director_url(url), additional_headers=referee_auth(instance), proxy=None
        ) as director,
        httpx2.AsyncClient(base_url=url, trust_env=False) as client,
    ):
        fetched = await client.get(
            "/referee/games/game/events", headers=referee_auth(instance)
        )
        assert [item["seq"] for item in fetched.json()] == list(range(5))
        await engine.fault(1, Seat.LANDLORD, "timeout")
        await engine.drain_notifications()
        assert await receive_sequences(director, 1) == [5]
        await assert_no_extra_after_close(director)
