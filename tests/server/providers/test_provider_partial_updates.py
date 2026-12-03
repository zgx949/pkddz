"""真实无网关响应、部分 POST 与持久化凭据版本的离线回归。"""

import json
from pathlib import Path

import pytest
from tests.agents.tooling.tool_support import Clock
from tests.server.arena_support import KEY, FakeDeepSeek, arena_bundle, client
from tests.server.bootstrap.serve_support import REFEREE
from tests.server.providers.test_provider_settings_api import NEW_KEY, URL

from pkddz.server.arena.arena_config import ArenaConfig
from pkddz.server.providers.provider_settings import ProviderSettings
from pkddz.server.serve import ServeDependencies, create_serve_app


def provider_update(kind):
    return {
        "kind": kind,
        "model_id": "custom-" + kind,
        "base_url": "https://" + kind + ".unit.example",
        "api_key": NEW_KEY + "-" + kind,
    }


def test_frontend_fixture_is_the_real_unconfigured_gateway_projection(tmp_path):
    fixture = (
        Path(__file__).resolve().parents[3]
        / "web/tests/arena/fixtures/unconfigured-providers.json"
    )
    config = ArenaConfig(ledger_path=tmp_path / "ledger.json")
    assert json.loads(fixture.read_text()) == ProviderSettings(config, KEY).public()
    assert KEY not in fixture.read_text()


@pytest.mark.parametrize("kinds", [("deepseek",), ("openai",), ("deepseek", "openai")])
async def test_partial_post_and_service_restart_leave_other_providers_untouched(
    tmp_path, monkeypatch, kinds
):
    fake = FakeDeepSeek()
    bundle, speech = await arena_bundle(tmp_path, monkeypatch, fake=fake)
    try:
        async with client(bundle) as http:
            before = (await http.get(URL)).json()
            response = await http.post(
                URL, json={"providers": [provider_update(kind) for kind in kinds]}
            )
            assert response.status_code == 200 and NEW_KEY not in response.text
            expected = response.json()
            assert_partial_projection(before, expected, kinds)
        assert set(bundle.arena.provider_settings.saved) == set(kinds)
        assert fake.requests == []
        manifest = bundle.manifest
    finally:
        await bundle.close()
    reopened = create_serve_app(
        manifest, REFEREE, dependencies=ServeDependencies(clock=Clock(), tts=speech)
    )
    try:
        await reopened.start()
        async with client(reopened) as http:
            response = await http.get(URL)
            assert response.json() == expected and NEW_KEY not in response.text
        assert_restored_secrets(reopened.arena.provider_settings, kinds)
        assert fake.requests == []
    finally:
        await reopened.close()


def assert_partial_projection(before, after, kinds):
    assert len(after["providers"]) == 4
    for original, actual in zip(before["providers"], after["providers"], strict=True):
        if actual["kind"] in kinds:
            update = provider_update(actual["kind"])
            assert actual["base_url"] == update["base_url"]
            assert actual["model_id"] == update["model_id"] and actual["configured"]
        else:
            assert actual == original
        if actual["kind"] in ("claude", "gemini"):
            assert actual["base_url"] == "" and not actual["configured"]


def assert_restored_secrets(settings, kinds):
    for kind in kinds:
        assert settings.current[kind].api_key.get_secret_value() == NEW_KEY + "-" + kind


async def test_partial_update_retains_other_credential_versions(tmp_path, monkeypatch):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch, fake=FakeDeepSeek())
    settings = bundle.arena.provider_settings
    try:
        async with client(bundle) as http:
            first = await http.post(
                URL, json={"providers": [provider_update("openai")]}
            )
            assert first.status_code == 200
            first_record = dict(settings.saved["openai"])
            identifier = first_record["credential_id"]
            credential = dict(settings.saved_keys[identifier])
            second = await http.post(
                URL, json={"providers": [provider_update("deepseek")]}
            )
            assert second.status_code == 200
        assert settings.saved["openai"] == first_record
        assert settings.saved_keys[identifier] == credential
        assert settings.saved["deepseek"]["credential_id"] != identifier
        restored = ProviderSettings(bundle.arena.config, KEY)
        assert_restored_secrets(restored, ("openai", "deepseek"))
        assert restored.public() == settings.public()
    finally:
        await bundle.close()


@pytest.mark.parametrize(
    "field,value",
    [
        ("kind", "claude"),
        ("model_id", "wrong-model"),
        ("base_url", "https://wrong.unit.example"),
        ("missing", None),
    ],
)
async def test_partial_post_keeps_credential_version_mismatch_fail_closed(
    tmp_path, monkeypatch, field, value
):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch, fake=FakeDeepSeek())
    settings = bundle.arena.provider_settings
    try:
        async with client(bundle) as http:
            response = await http.post(
                URL, json={"providers": [provider_update("openai")]}
            )
            assert response.status_code == 200
        identifier = settings.saved["openai"]["credential_id"]
        records = json.loads(settings.keys_path.read_text())
        if field == "missing":
            del records[identifier]
        else:
            records[identifier][field] = value
        settings.keys_path.write_text(json.dumps(records))
        with pytest.raises(ValueError, match="供应商凭据"):
            ProviderSettings(bundle.arena.config, KEY)
    finally:
        await bundle.close()


@pytest.mark.parametrize("base_url", ["", "http://public.example"])
async def test_single_gateway_post_with_invalid_url_stays_atomic(
    tmp_path, monkeypatch, base_url
):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch, fake=FakeDeepSeek())
    try:
        async with client(bundle) as http:
            before = (await http.get(URL)).json()
            item = {**provider_update("openai"), "base_url": base_url}
            response = await http.post(URL, json={"providers": [item]})
            assert response.status_code == 422 and NEW_KEY not in response.text
            assert (await http.get(URL)).json() == before
        assert not bundle.arena.provider_settings.path.exists()
        assert not bundle.arena.provider_settings.keys_path.exists()
    finally:
        await bundle.close()
