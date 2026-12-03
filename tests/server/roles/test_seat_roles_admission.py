"""No-side-effect HTTP validation, failed publication and cancellation ownership."""

import asyncio
from decimal import Decimal

import pytest
from tests.server.arena_support import FakeDeepSeek, arena_bundle, client
from tests.server.roles.seat_roles_support import chosen_roles
from tests.server.showmatch.showmatch_support import BOTS, bundle_at

from pkddz.server.arena import arena_show
from pkddz.server.director.referee_models import RefereeError
from pkddz.server.roles.seat_roles_store import DIRECTORY, read_snapshot
from pkddz.server.showmatch.live import showmatch_session
from pkddz.server.showmatch.showmatch_models import ShowmatchCreate


def request_roles():
    return [role.model_dump(mode="json") for role in chosen_roles()]


@pytest.mark.parametrize("mode", ["arena", "showmatch"])
@pytest.mark.parametrize(
    "damage", ["short", "unknown", "style", "unconfigured", "bypass"]
)
async def test_invalid_http_has_no_snapshot_facts_or_new_owner(
    tmp_path, monkeypatch, mode, damage
):
    bundle, _ = await bundle_at(tmp_path, monkeypatch)
    body = {"players": ["greedy_bot"] * 3, "roles": request_roles()}
    if damage == "short":
        body["roles"] = body["roles"][:2]
    elif damage == "unknown":
        body["roles"][0]["voice_profile"] = "unapproved-cloud"
    elif damage == "style":
        body["roles"][0]["custom_style"] = ""
    elif damage == "unconfigured":
        body["players"][0] = "gemini"
    else:
        body["provider_url"] = "https://unapproved.invalid"
    try:
        async with client(bundle) as http:
            response = await http.post(f"/api/{mode}/games", json=body)
        assert response.status_code in (422, 503)
        assert bundle.arena.admission.owner_id is None
        assert not (tmp_path / DIRECTORY).exists()
        assert bundle.arena.games == {} and bundle.showmatch.session.games == {}
        assert bundle.arena.ledger.game_ids() == ()
    finally:
        await bundle.close()


async def test_role_capabilities_local_guard_and_no_provider_or_tts(
    tmp_path, monkeypatch
):
    bundle, speech = await arena_bundle(tmp_path, monkeypatch)
    try:
        async with client(bundle) as http:
            response = await http.get("/api/arena/role-options")
        assert response.status_code == 200
        assert len(response.json()["voices"]) == 3
        assert len(response.json()["presets"]) == 4
        assert speech.calls == [] and bundle.arena.ledger.game_ids() == ()
        async with client(bundle, host="203.0.113.10") as http:
            blocked = await http.get("/api/arena/role-options")
            create = await http.post(
                "/api/arena/games", json={"roles": request_roles()}
            )
        assert blocked.status_code == create.status_code == 403
        assert not (tmp_path / DIRECTORY).exists()
    finally:
        await bundle.close()


@pytest.mark.parametrize("mode", ["arena", "showmatch"])
async def test_failed_snapshot_cannot_launch_or_pollute_another_game(
    tmp_path, monkeypatch, mode
):
    bundle, _ = await bundle_at(tmp_path, monkeypatch)

    def fail(*_args):
        raise OSError("synthetic role publication fault")

    try:
        target = arena_show
        if mode == "showmatch":
            target = showmatch_session
        monkeypatch.setattr(target, "write_snapshot", fail)
        if mode == "arena":
            with pytest.raises(OSError):
                await bundle.arena.create(
                    BOTS, 4, Decimal("0.50"), roles=chosen_roles()
                )
            assert bundle.arena.admission.owner_id is None
        else:
            session = bundle.showmatch.session
            with pytest.raises(OSError):
                await session.create(
                    ShowmatchCreate(players=BOTS, roles=chosen_roles())
                )
            failed = session.current
            assert failed == bundle.arena.admission.owner_id
            assert session.status(failed).status == "error"
            with pytest.raises(RefereeError) as blocked:
                await session.create(ShowmatchCreate(players=BOTS))
            assert blocked.value.status == 409
            await session.control(failed, "stop")
            assert session.status(failed).status == "stopped"
        assert bundle.arena.ledger.game_ids() == ()
        assert not (tmp_path / DIRECTORY).exists()
        assert (
            bundle.controller.driver_task(bundle.arena.admission.owner_id or "absent")
            is None
        )
    finally:
        await bundle.close()


async def test_concurrent_create_and_cancel_keeps_one_immutable_owner(
    tmp_path, monkeypatch
):
    entered, release = asyncio.Event(), asyncio.Event()

    async def held(_request):
        entered.set()
        await release.wait()

    bundle, _ = await arena_bundle(tmp_path, monkeypatch, fake=FakeDeepSeek(gate=held))
    # Cancel the HTTP waiter at the existing startup wait, never the owned driver.
    original_wait = asyncio.Event.wait
    waiter = None

    async def wait(event):
        if asyncio.current_task() is waiter and bundle.arena.current is not None:
            asyncio.current_task().cancel()
        return await original_wait(event)

    try:
        monkeypatch.setattr(asyncio.Event, "wait", wait)
        waiter = asyncio.create_task(
            bundle.arena.create(
                ("deepseek",) * 3, 60, Decimal("0.50"), roles=chosen_roles()
            )
        )
        with pytest.raises(asyncio.CancelledError):
            await waiter
        game_id = bundle.arena.current
        saved = read_snapshot(bundle.database.path, game_id)
        assert saved.names() == tuple(role.display_name for role in chosen_roles())
        assert bundle.arena.admission.owner_id == game_id
        assert not bundle.arena.games[game_id].task.done()
        with pytest.raises(RefereeError) as blocked:
            await bundle.arena.create(BOTS, 3, Decimal("0.50"))
        assert blocked.value.status == 409
        assert len(list((tmp_path / DIRECTORY).glob("*.json"))) == 1
        assert read_snapshot(bundle.database.path, game_id) == saved
    finally:
        await bundle.close()
