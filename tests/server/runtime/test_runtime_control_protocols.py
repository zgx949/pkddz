"""B2 实际 RefereeApi 鉴权/409/503、导演 seq 去重、MCP 与 Show 同 rev。"""

import httpx2
from tests.server.http.player_support import loopback, mcp_client
from tests.server.runtime.control_evidence import write_facts
from tests.server.runtime.control_protocol_support import ProtocolHarness
from tests.server.runtime.control_support import ProviderGate, response, started, submit
from tests.server.runtime.test_runtime_notifications import (
    assert_no_extra_after_close,
    director_url,
    receive_sequences,
    referee_auth,
)
from websockets.asyncio.client import connect

from pkddz.engine import GameStatus, Seat


async def test_real_http_mcp_director_and_show_share_commit_prefix(tmp_path):
    instance = ProtocolHarness(tmp_path)
    provider = instance.provider()
    instance.external.add(("game", Seat.FARMER_ONE))
    try:
        async with (
            loopback(instance) as url,
            connect(
                director_url(url), additional_headers=referee_auth(instance), proxy=None
            ) as director,
            httpx2.AsyncClient(base_url=url, trust_env=False) as client,
        ):
            await started(instance, provider)
            assert await control_status(client, instance, "resume") == 409
            before = await timeline(client, instance)
            await verify_authentication(client, instance)
            assert await control_status(client, instance, "suspend") == 200
            assert await control_status(client, instance, "suspend") == 200
            paused = await timeline(client, instance)
            assert paused["rev"] == before["rev"] == 1
            assert_overlay_status(paused, "SUSPENDED")
            provider.script.append(response(submit(taunt="offline speech")))
            assert await control_status(client, instance, "resume") == 200
            await instance.gates[("game", Seat.LANDLORD)].driver.task
            await verify_external_mcp(client, instance, url)
            await verify_protocol_prefix(instance, client, director)
    finally:
        await instance.close()


async def control_status(client, instance, action):
    response = await client.post(
        f"/referee/games/game/{action}", headers=referee_auth(instance)
    )
    return response.status_code


async def timeline(client, instance):
    response = await client.get(
        "/referee/games/game/timeline", headers=referee_auth(instance)
    )
    assert response.status_code == 200
    return response.json()


def assert_overlay_status(timeline, status):
    overlays = [clip for clip in timeline["clips"] if clip["track"] == "overlay"]
    assert overlays[-1]["payload"]["status"] == status


async def verify_authentication(client, instance):
    path = "/referee/games/game/suspend"
    assert (await client.post(path)).status_code == 401
    assert (await client.post(path, headers=instance.auth())).status_code == 401
    assert (
        await client.post(path, headers={"Authorization": "Bearer wrong"})
    ).status_code == 401
    assert instance.registry.game("game").engine.state.status == GameStatus.PLAYING


async def verify_external_mcp(client, instance, url):
    client.headers.update(instance.auth(1))
    game = instance.registry.game("game")
    budget = game.turn_runtime().budget
    assert budget.snapshot().queries_left == 16
    async with mcp_client(client, f"{url}/mcp") as mcp:
        result = await mcp.call_tool("get_rules", {})
        assert not result.is_error
        assert budget.snapshot().queries_left == 15
        result = await mcp.call_tool(
            "submit_action", {"turn_id": 2, "request_id": "mcp-pass", "cards": "PASS"}
        )
        assert result.structured_content["ok"] is True
    await game.engine.drain_notifications()


async def verify_protocol_prefix(instance, client, director):
    stored = instance.events()
    expected = list(range(3, len(stored)))
    received = await receive_sequences(director, len(expected))
    assert received == expected
    await instance.app.state.sync_hub.publish_committed(
        instance.registry.game("game").engine.state
    )
    await assert_no_extra_after_close(director)
    result = await timeline(client, instance)
    assert result["rev"] == 1
    assert max(clip["event_seq"] for clip in result["clips"]) == stored[-1]["seq"]
    assert_overlay_status(result, "PLAYING")
    media = next(
        clip["payload"] for clip in result["clips"] if clip["track"] == "audio:0"
    )
    assert (await client.get(media["src"])).content[:4] == b"RIFF"
    assert (await client.get(media["envelope"])).json() == [0.125] * 4
    assert not (instance.config.local.overrides / "game.json").exists()
    write_facts(instance, "protocol-facts", frames={"director_sequences": received})


async def test_real_referee_http_isolation_503_is_static_and_other_game_works(tmp_path):
    gate = ProviderGate(swallow=True)

    async def timeout(task):
        await gate.cancelled.wait()
        return task.done()

    instance = ProtocolHarness(tmp_path, stop=timeout)
    instance.provider(script=[gate])
    task = instance.controller.launch("game")
    try:
        await gate.entered.wait()
        async with (
            loopback(instance) as url,
            httpx2.AsyncClient(
                base_url=url, headers=referee_auth(instance), trust_env=False
            ) as client,
        ):
            for action in ("suspend", "resume", "suspend"):
                result = await client.post(f"/referee/games/game/{action}")
                assert result.status_code == 503
                assert result.json() == {"detail": "Resource unavailable"}
            result = await client.post("/referee/games/other/suspend")
            assert result.status_code == 200
            assert not task.done()
            assert (
                instance.registry.database.connection.execute("SELECT 1").fetchone()[0]
                == 1
            )
            gate.release.set()
            await task
    finally:
        gate.release.set()
        await task
        await instance.close()
