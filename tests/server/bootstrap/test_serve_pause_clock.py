"""真实服务控制后的 Show 时间轴必须仍可读取；禁止以假余额/事件绕过。"""

import json

import httpx2
from tests.agents.tooling.tool_support import Clock
from tests.server.bootstrap.serve_support import REFEREE, fixture_manifest

from pkddz.server.bootstrap.serve_config import load_manifest
from pkddz.server.serve import ServeDependencies, create_serve_app
from pkddz.store import read_events


async def test_pause_resume_with_elapsed_clock_preserves_readable_timeline(tmp_path):
    path, _ = fixture_manifest(tmp_path)
    clock = Clock()
    clock.advance(1000)
    bundle = create_serve_app(
        load_manifest(path), REFEREE, dependencies=ServeDependencies(clock=clock)
    )
    await bundle.start()
    try:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(bundle.app),
            base_url="http://localhost",
            headers={"Authorization": f"Bearer {REFEREE}"},
        ) as client:
            assert (await client.post("/referee/games/game/suspend")).status_code == 200
            clock.advance(700)
            assert (await client.post("/referee/games/game/resume")).status_code == 200
            facts = read_events(bundle.database.connection, "game")
            (tmp_path / "pause-resume-facts.json").write_text(
                json.dumps(facts, indent=2)
            )
            response = await client.get("/referee/games/game/timeline")
            assert response.status_code == 200, response.text
            assert facts[-1]["game_clock_ms"] == facts[-2]["game_clock_ms"]
    finally:
        await bundle.close()
