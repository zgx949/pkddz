"""新API沿同源loopback/Host/Origin门，私有archive叠原裁判认证。"""

import pytest
from tests.server.arena_support import client
from tests.server.serve_support import REFEREE
from tests.server.showmatch_sdk_support import HTTPGate, ScriptedSDK
from tests.server.showmatch_support import bundle_at


async def test_live_is_public_but_archive_requires_referee_and_no_human_route(
    tmp_path, monkeypatch
):
    model, gate = ScriptedSDK(), HTTPGate()
    model.before = gate
    bundle, _ = await bundle_at(tmp_path, monkeypatch, model=model)
    try:
        async with client(bundle) as http:
            assert (await http.get("/api/showmatch/status")).json() == {
                "enabled": True,
                "active": None,
            }
            created = await http.post("/api/showmatch/games", json={})
            assert created.status_code == 201
            game_id = created.json()["game_id"]
            await gate.entered.wait()
            live = (await http.get(f"/api/showmatch/games/{game_id}/live")).json()
            assert live["bid_view"]["bottom_cards"] is None
            assert len(live["bid_view"]["hands"]) == 3
            assert all(len(hand) == 17 for hand in live["bid_view"]["hands"])
            assert "seed" not in str(live) and "Header" not in str(live)
            path = f"/api/showmatch/games/{game_id}/archive"
            assert (await http.get(path)).status_code == 401
            archive = await http.get(
                path, headers={"Authorization": f"Bearer {REFEREE}"}
            )
            assert (
                archive.status_code == 200
                and archive.json()["journal"]["records"][0]["game_id"] == game_id
            )
            assert (
                await http.post(f"/api/showmatch/games/{game_id}/tools", json={})
            ).status_code == 422
    finally:
        gate.release.set()
        await bundle.close()


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://evil.example"},
        {"Host": "evil.example:8100"},
        {"X-Arena-Request": "0"},
        {"Sec-Fetch-Site": "cross-site"},
    ],
)
async def test_write_guard_rejects_before_creating_journal(
    tmp_path, monkeypatch, headers
):
    bundle, model = await bundle_at(tmp_path, monkeypatch)
    try:
        async with client(bundle) as http:
            result = await http.post("/api/showmatch/games", json={}, headers=headers)
            assert result.status_code == 403
        assert bundle.arena.ledger.game_ids() == () and model.requests == []
    finally:
        await bundle.close()


@pytest.mark.parametrize(
    "raw",
    [
        '{"players":["human","greedy_bot","random_bot"]}',
        '{"seed":1}',
        '{"mode_id":"other"}',
        '{"cost_cap_usd":"bad"}',
        '{"mode_id":"happy-call-rob/v1","mode_id":"happy-call-rob/v1"}',
        "x" * 4097,
    ],
)
async def test_input_limits_duplicate_keys_and_frozen_roster(
    tmp_path, monkeypatch, raw
):
    bundle, model = await bundle_at(tmp_path, monkeypatch)
    try:
        async with client(bundle) as http:
            result = await http.post(
                "/api/showmatch/games",
                content=raw,
                headers={"Content-Type": "application/json"},
            )
            assert result.status_code == 422
        assert bundle.arena.ledger.game_ids() == () and model.requests == []
    finally:
        await bundle.close()
