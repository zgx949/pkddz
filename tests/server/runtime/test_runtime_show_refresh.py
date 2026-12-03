"""B1 与已合阶段2A真实编译/媒体服务同rev事实刷新协同。"""

from dataclasses import replace

import httpx2
from tests.agents.tooling.tool_support import Clock
from tests.server.http.show_media_support import media_payload, show_harness
from tests.server.runtime.runtime_support import utc

from pkddz.engine import Seat
from pkddz.server import AppExtensions, RuntimeRegistry, create_app


async def test_runtime_commits_refresh_real_show_source_at_same_revision(tmp_path):
    setup = show_harness(tmp_path)
    registry = RuntimeRegistry.open(setup.config.referee.database, Clock(), utc)
    config = replace(
        setup.config,
        referee=replace(setup.config.referee, control=registry_control(registry)),
    )
    app = create_app(config, AppExtensions(on_hub=registry.bind_hub))
    try:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app),
            base_url="http://127.0.0.1",
            headers={"Authorization": f"Bearer {setup.config.auth.token}"},
            trust_env=False,
        ) as client:
            path = "/referee/games/g_test/timeline"
            initial = (await client.get(path)).json()
            assert initial["rev"] == 1
            initial_media = media_payload(initial)
            assert (await client.get(initial_media["src"])).content[:4] == b"RIFF"
            game = registry.game("g_test")
            await game.sessions[Seat.FARMER_ONE].dispatch(
                "submit_action", {"turn_id": 2, "request_id": "pass", "cards": "PASS"}
            )
            await game.engine.drain_notifications()
            refreshed = (await client.get(path)).json()
            assert refreshed["rev"] == 1
            assert max(clip["event_seq"] for clip in refreshed["clips"]) == 7
            assert media_payload(refreshed) == initial_media
            await assert_suspended_refresh(client, registry, setup, path)
    finally:
        await registry.close()


def registry_control(registry):
    async def control(game_id, action):
        if action == "suspend":
            return await registry.suspend_manual(game_id)
        return await registry.resume_manual(game_id)

    return control


async def assert_suspended_refresh(client, registry, setup, path):
    await registry.suspend_manual("g_test")
    refreshed = (await client.get(path)).json()
    assert refreshed["rev"] == 1
    assert max(clip["event_seq"] for clip in refreshed["clips"]) == 8
    overlays = [clip for clip in refreshed["clips"] if clip["track"] == "overlay"]
    assert overlays[-1]["payload"]["status"] == "SUSPENDED"
    payload = media_payload(refreshed)
    assert (await client.get(payload["envelope"])).json() == [0.125] * 4
    assert setup.registry.hashes
    assert not (setup.config.local.overrides / "g_test.json").exists()
