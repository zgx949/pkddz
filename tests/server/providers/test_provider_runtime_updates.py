"""Item103 新局真实序列化模型、动态 origin、每局快照与未知费用。"""

import asyncio
import json

import pytest
from tests.server.arena_support import FakeDeepSeek, arena_bundle, client
from tests.server.providers.gateway_support import gateway_bundle
from tests.server.providers.test_provider_settings_api import NEW_KEY, URL, update
from tests.server.showmatch.showmatch_sdk_support import HTTPGate
from tests.server.showmatch.showmatch_support import bundle_at, finish, start


@pytest.mark.parametrize("mode", ["classic", "showmatch"])
async def test_deepseek_update_reaches_new_model_origin_and_unpriced_ledger(
    tmp_path, monkeypatch, mode
):
    bundle, model = await deepseek_bundle(tmp_path, monkeypatch, mode)
    try:
        async with client(bundle) as http:
            changed = await http.post(
                URL,
                json=update(
                    model_id="custom-deepseek",
                    base_url="http://127.0.0.1:9988/",
                    api_key=NEW_KEY,
                ),
            )
            assert changed.status_code == 200
            game_id = await complete_game(bundle, http, mode)
            assert model.requests
            assert all(
                str(request.url) == "http://127.0.0.1:9988/v1/chat/completions"
                for request in model.requests
            )
            assert all(
                json.loads(request.content)["model"] == "custom-deepseek"
                for request in model.requests
            )
            assert all(
                request.headers["authorization"] == "Bearer " + NEW_KEY
                for request in model.requests
            )
            ledger = bundle.arena.ledger
            assert ledger.has_unpriced and ledger.game(game_id)[1] is None
            assert (await http.get(URL)).json()["providers"][0][
                "pricing_mode"
            ] == "unpriced"
    finally:
        await bundle.close()


async def deepseek_bundle(tmp_path, monkeypatch, mode):
    if mode == "showmatch":
        return await bundle_at(
            tmp_path, monkeypatch, changes={"budget_limit_enabled": False}
        )
    fake = FakeDeepSeek()
    bundle, _ = await arena_bundle(
        tmp_path, monkeypatch, fake=fake, changes={"budget_limit_enabled": False}
    )
    return bundle, fake


async def complete_game(bundle, http, mode, players=None):
    if mode == "showmatch":
        if players is None:
            created = await start(bundle)
        else:
            created = await start(bundle, players=players)
        await finish(bundle, created.game_id)
        return created.game_id
    payload = {}
    if players is not None:
        payload["players"] = players
    result = await http.post("/api/arena/games", json=payload)
    assert result.status_code == 201, result.text
    game_id = result.json()["active_game_id"]
    await bundle.arena.games[game_id].task
    return game_id


@pytest.mark.parametrize("mode", ["classic", "showmatch"])
async def test_three_native_protocols_rebind_only_to_trusted_new_origins(
    tmp_path, monkeypatch, mode
):
    bundle, model, _ = await gateway_bundle(tmp_path, monkeypatch)
    model.session = None
    monkeypatch.setattr(
        "tests.server.providers.gateway_support.check_auth", check_new_auth
    )
    try:
        updates = [
            {
                "kind": kind,
                "model_id": "custom-" + kind,
                "base_url": "https://" + kind + ".unit.example:9443/",
                "api_key": NEW_KEY + "-" + kind,
            }
            for kind in ("openai", "claude", "gemini")
        ]
        async with client(bundle) as http:
            result = await http.post(URL, json={"providers": updates})
            assert result.status_code == 200 and NEW_KEY not in result.text
            await complete_game(bundle, http, mode, ("openai", "claude", "gemini"))
        assert {request.url.host for request in model.requests} == {
            "openai.unit.example",
            "claude.unit.example",
            "gemini.unit.example",
        }
        assert all(request.url.port == 9443 for request in model.requests)
        assert all(check_model(request) for request in model.requests)
    finally:
        await bundle.close()


def check_new_auth(protocol, request):
    header, kind = {
        "responses": ("authorization", "openai"),
        "messages": ("authorization", "claude"),
        "generateContent": ("x-goog-api-key", "gemini"),
    }[protocol]
    assert request.headers[header].endswith(NEW_KEY + "-" + kind)
    assert request.url.host == kind + ".unit.example"


def check_model(request):
    if request.url.path.startswith("/v1beta/"):
        return request.url.path == "/v1beta/models/custom-gemini:generateContent"
    return (
        json.loads(request.content)["model"]
        == "custom-" + request.url.host.split(".")[0]
    )


async def test_midgame_update_is_frozen_across_bid_to_play_and_lazy_seats(
    tmp_path, monkeypatch
):
    bundle, model = await bundle_at(
        tmp_path, monkeypatch, changes={"budget_limit_enabled": False}
    )
    model.before = gate = HTTPGate()
    try:
        created = await start(bundle)
        await gate.entered.wait()
        async with client(bundle) as http:
            assert (
                await http.post(
                    URL,
                    json=update(
                        model_id="next-model",
                        base_url="https://next.unit.example",
                        api_key=NEW_KEY,
                    ),
                )
            ).status_code == 200
        gate.release.set()
        model.before = None
        await finish(bundle, created.game_id)
        assert all(request.url.host == "api.deepseek.com" for request in model.requests)
        assert all(
            json.loads(request.content)["model"] == "deepseek-flash"
            for request in model.requests
        )
        model.requests.clear()
        next_game = await start(bundle)
        await finish(bundle, next_game.game_id)
        assert all(
            request.url.host == "next.unit.example" for request in model.requests
        )
        assert all(
            json.loads(request.content)["model"] == "next-model"
            for request in model.requests
        )
        await asyncio.sleep(0)
    finally:
        gate.release.set()
        await bundle.close()
