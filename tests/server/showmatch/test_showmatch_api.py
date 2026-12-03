"""新API沿同源loopback/Host/Origin门，私有archive叠原裁判认证。"""

import pytest
from tests.server.arena_support import client
from tests.server.bootstrap.serve_support import REFEREE
from tests.server.showmatch.showmatch_sdk_support import HTTPGate, ScriptedSDK
from tests.server.showmatch.showmatch_support import bundle_at, finish, start, wait_bid

from pkddz.engine.bidding import bid_game
from pkddz.server.showmatch.showmatch_history import read_facts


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


@pytest.mark.parametrize("damage", ["deal_id", "status", "event"])
async def test_authenticated_archive_rejects_real_canonical_conflicts_readonly(
    tmp_path, monkeypatch, damage
):
    bundle, model = await bundle_at(tmp_path, monkeypatch)
    try:
        game = await finish(bundle, (await start(bundle)).game_id)
        path = f"/api/showmatch/games/{game.game_id}/archive"
        async with client(bundle) as http:
            headers = {"Authorization": f"Bearer {REFEREE}"}
            normal = await http.get(path, headers=headers)
            assert normal.status_code == 200
            assert normal.json()["canonical_play"]["game"]["status"] == "FINISHED"
            assert (await http.get(path)).status_code == 401
            damage_canonical(bundle.database.connection, game.game_id, damage)
            before = (
                game.owner.path.read_bytes(),
                bundle.arena.ledger.path.read_bytes(),
            )
            calls = len(model.requests)
            with pytest.raises(ValueError):
                read_facts(
                    bundle.database.path, bundle.showmatch.session.config, game.game_id
                )
            response = await http.get(path, headers=headers)
            assert (
                response.status_code == 503 and "canonical_play" not in response.json()
            )
            live = await http.get(f"/api/showmatch/games/{game.game_id}/live")
            assert live.status_code == 200 and live.json()["timeline"] is None
            assert live.json()["status"] == "error"
            assert (
                game.owner.path.read_bytes(),
                bundle.arena.ledger.path.read_bytes(),
            ) == before
            assert len(model.requests) == calls and game.play_task.done()
    finally:
        await bundle.close()


def damage_canonical(connection, game_id, damage):
    if damage == "event":
        # 真实append-only SQL仍生效；追加typed合法但fold非法的第二Created。
        connection.execute(
            "INSERT INTO events (game_id,seq,type,payload_json,ts,game_clock_ms) "
            "SELECT game_id,(SELECT max(seq)+1 FROM events WHERE game_id=?),"
            "type,payload_json,ts,"
            "(SELECT max(game_clock_ms) FROM events WHERE game_id=?) "
            "FROM events WHERE game_id=? AND seq=0",
            (game_id, game_id, game_id),
        )
    elif damage == "status":
        connection.execute("UPDATE games SET status='SUSPENDED' WHERE id=?", (game_id,))
    else:
        connection.execute(
            "UPDATE games SET deal_id='conflicting-metadata-deal' WHERE id=?",
            (game_id,),
        )
    connection.commit()


async def test_archive_rejects_actual_sql_commit_without_attached_and_get_cannot_repair(
    tmp_path, monkeypatch
):
    bundle, model = await bundle_at(tmp_path, monkeypatch)

    def fail_attach(*_args):
        raise OSError("offline before Attached after real SQL commit")

    try:
        with monkeypatch.context() as fault:
            fault.setattr(bid_game.BidBoundary, "attach_play", fail_attach)
            result = await start(bundle)
            game = await wait_bid(bundle, result.game_id)
        assert game.bid.state.prepared is not None and not game.bid.state.attached
        assert game.play_task is None and isinstance(game.failure, OSError)
        facts = read_facts(
            bundle.database.path, bundle.showmatch.session.config, game.game_id
        )
        assert facts.game is not None and len(facts.events) == 2
        before = (game.owner.path.read_bytes(), bundle.arena.ledger.path.read_bytes())
        calls = len(model.requests)
        async with client(bundle) as http:
            response = await http.get(
                f"/api/showmatch/games/{game.game_id}/archive",
                headers={"Authorization": f"Bearer {REFEREE}"},
            )
            assert (
                response.status_code == 503 and "canonical_play" not in response.json()
            )
        assert (
            game.play_task is None
            and bundle.controller.driver_task(game.game_id) is None
        )
        assert bundle.registry.active_budget(game.game_id) is None
        assert (
            game.owner.path.read_bytes(),
            bundle.arena.ledger.path.read_bytes(),
        ) == before
        assert len(model.requests) == calls
    finally:
        await bundle.close()
