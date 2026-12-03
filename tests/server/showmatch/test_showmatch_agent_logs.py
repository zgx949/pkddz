"""真实离线 SDK/双流监控，叫抢独立可读且物理席位跨阶段一致。"""

import pytest
from tests.server.arena_support import client
from tests.server.bootstrap.serve_support import REFEREE
from tests.server.showmatch.showmatch_sdk_support import HTTPGate, ScriptedSDK
from tests.server.showmatch.showmatch_support import (
    BOTS,
    bundle_at,
    finish,
    frozen_state,
    start,
)

from pkddz.store import read_llm_calls, showmatch

AUTH = {"Authorization": f"Bearer {REFEREE}"}


async def test_local_bot_game_has_no_model_dialogue(tmp_path, monkeypatch):
    bundle, model = await bundle_at(tmp_path, monkeypatch)
    try:
        result = await start(bundle, players=BOTS)
        await finish(bundle, result.game_id)
        async with client(bundle) as http:
            response = await http.get(
                f"/referee/games/{result.game_id}/llm-calls", headers=AUTH
            )
        assert response.status_code == 200 and response.json()["items"] == []
        assert model.requests == []
    finally:
        await bundle.close()


async def test_merged_bid_calls_tools_and_engine_to_physical(tmp_path, monkeypatch):
    bundle, model = await bundle_at(tmp_path, monkeypatch)
    try:
        result = await start(bundle)
        game = await finish(bundle, result.game_id)
        journal_before = game.owner.path.read_bytes()
        ledger_before = bundle.arena.ledger.path.read_bytes()
        requests_before = len(model.requests)
        mapping = frozen_state(game).engine_to_physical
        sql_calls = read_llm_calls(bundle.database.connection, result.game_id)
        async with client(bundle) as http:
            url = f"/referee/games/{result.game_id}/llm-calls"
            response = await http.get(url, headers=AUTH)
            assert response.status_code == 200, response.text
            entries = response.json()["items"]
            assert {entry["phase"] for entry in entries} == {"bid", "play"}
            assert {entry["kind"] for entry in entries} >= {
                "call",
                "BidRequestStarted",
                "BidToolCalled",
            }
            assert_bid_io(entries)
            await assert_physical_filters(http, url, sql_calls, mapping)
            await assert_transition_prefix(http, url, game, monkeypatch)
            assert (await http.get(url)).status_code == 401
        assert len(model.requests) == requests_before
        assert game.owner.path.read_bytes() == journal_before
        assert bundle.arena.ledger.path.read_bytes() == ledger_before
    finally:
        await bundle.close()


def assert_bid_io(entries):
    bid = [
        entry
        for entry in entries
        if entry["phase"] == "bid" and entry["kind"] == "call"
    ]
    assert bid and bid[0]["request"]["messages"]
    assert bid[0]["response"]["tool_calls"][0]["name"] == "submit_bid"
    assert bid[0]["physical_seat"] == bid[0]["seat"]
    assert bid[0]["decision_id"] == bid[0]["turn_id"]
    assert bid[0]["input_tokens"] > 0 and bid[0]["model_id"]


async def assert_transition_prefix(http, url, game, monkeypatch):
    """SQL 已前进但读取到锁席前 sidecar 前缀时，不按默认席位投影。"""
    records = game.owner.journal.records
    cut = next(record.seq for record in records if record.type == "BidLandlordLocked")
    cache = tuple(
        item for item in game.owner.journal.request_cache if item.record_seq < cut
    )
    prefix = showmatch.Journal(records=records[:cut], request_cache=cache)
    with monkeypatch.context() as patch:
        patch.setattr(showmatch, "read_showmatch_journal", lambda _path: prefix)
        response = await http.get(url, headers=AUTH)
    assert response.status_code == 200
    assert all(entry["phase"] == "bid" for entry in response.json()["items"])


async def assert_physical_filters(http, url, calls, mapping):
    for seat in range(3):
        await assert_physical_seat(http, url, calls, mapping, seat)


async def assert_physical_seat(http, url, calls, mapping, seat):
    page = (await http.get(url + f"?seat={seat}&phase=play", headers=AUTH)).json()
    assert all(
        entry["seat"] == seat and entry["phase"] == "play" for entry in page["items"]
    )
    expected = [call.id for call in calls if mapping[call.seat] == seat]
    assert [entry["seq"] for entry in page["items"]] == expected


async def test_bid_started_available_before_sql_game_and_incremental_completion(
    tmp_path, monkeypatch
):
    model, gate = ScriptedSDK(), HTTPGate()
    model.before = gate
    bundle, _ = await bundle_at(tmp_path, monkeypatch, model=model)
    try:
        result = await start(bundle)
        await gate.entered.wait()
        url = f"/referee/games/{result.game_id}/llm-calls"
        async with client(bundle) as http:
            first = (await http.get(url, headers=AUTH)).json()
            assert first["items"][-1]["kind"] == "BidRequestStarted"
            assert all(entry["phase"] == "bid" for entry in first["items"])
            gate.release.set()
            await finish(bundle, result.game_id)
            next_page = (
                await http.get(
                    url + f"?after_id={first['next_after_id']}", headers=AUTH
                )
            ).json()
            assert any(entry["kind"] == "call" for entry in next_page["items"])
            assert all(
                entry["id"] > first["next_after_id"] for entry in next_page["items"]
            )
    finally:
        gate.release.set()
        await bundle.close()


@pytest.mark.parametrize(
    "damage,status", [("missing", 404), ("symlink", 503), ("corrupt", 503)]
)
async def test_sidecar_readonly_identity_boundary(
    tmp_path, monkeypatch, damage, status
):
    bundle, _ = await bundle_at(tmp_path, monkeypatch)
    try:
        path = tmp_path / "journals" / "showmatch-missing.json"
        if damage == "symlink":
            outside = tmp_path / "outside.json"
            outside.write_text("private-content")
            path.symlink_to(outside)
        elif damage == "corrupt":
            path.write_text("private-content")
        async with client(bundle) as http:
            response = await http.get(
                "/referee/games/showmatch-missing/llm-calls", headers=AUTH
            )
        assert response.status_code == status
        assert (
            "private-content" not in response.text
            and str(tmp_path) not in response.text
        )
    finally:
        await bundle.close()
