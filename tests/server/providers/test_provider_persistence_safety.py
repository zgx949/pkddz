"""Item103 原子配置失败不跨 origin 泄密，受限文件与服务重启恢复。"""

import pytest
from tests.agents.tooling.tool_support import Clock
from tests.server.arena_support import KEY, FakeDeepSeek, arena_bundle, client
from tests.server.bootstrap.serve_support import REFEREE
from tests.server.providers.test_provider_settings_api import NEW_KEY, URL, update

from pkddz.server.providers import provider_settings
from pkddz.server.providers.provider_models import ProviderUpdates
from pkddz.server.providers.provider_settings import ProviderSettings
from pkddz.server.serve import ServeDependencies, create_serve_app


async def test_service_restart_restores_model_origin_and_key_without_env_changes(
    tmp_path, monkeypatch
):
    bundle, speech = await arena_bundle(tmp_path, monkeypatch, fake=FakeDeepSeek())
    manifest = bundle.manifest
    try:
        async with client(bundle) as http:
            saved = await http.post(
                URL,
                json=update(
                    model_id="restart-model",
                    base_url="https://restart.unit.example",
                    api_key=NEW_KEY,
                ),
            )
            assert saved.status_code == 200
        expected = saved.json()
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
        assert (
            reopened.arena.provider_settings.current[
                "deepseek"
            ].api_key.get_secret_value()
            == NEW_KEY
        )
    finally:
        await reopened.close()


async def test_failed_configuration_commit_never_binds_new_key_to_old_origin(
    tmp_path, monkeypatch
):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch, fake=FakeDeepSeek())
    settings = bundle.arena.provider_settings
    settings.update(
        ProviderUpdates.model_validate(
            update(
                model_id="old-model", base_url="https://old.unit.example", api_key=KEY
            )
        )
    )
    original = provider_settings.write_settings

    def fail_config(path, value):
        if path == settings.path:
            raise OSError("synthetic fsync failure")
        return original(path, value)

    monkeypatch.setattr(provider_settings, "write_settings", fail_config)
    try:
        async with client(bundle) as http:
            failed = await http.post(
                URL,
                json=update(
                    model_id="new-model",
                    base_url="https://new.unit.example",
                    api_key=NEW_KEY,
                ),
            )
            assert failed.status_code == 503 and NEW_KEY not in failed.text
        restored = ProviderSettings(bundle.arena.config, KEY)
        selected = restored.current["deepseek"]
        assert selected.base_url == "https://old.unit.example"
        assert selected.model_id == "old-model"
        assert selected.api_key.get_secret_value() == KEY
        assert settings.current["deepseek"] == selected
    finally:
        await bundle.close()


@pytest.mark.parametrize("damage", ["symlink", "hardlink", "public"])
async def test_restricted_credential_file_cannot_be_replaced_through_unsafe_path(
    tmp_path, monkeypatch, damage
):
    bundle, _ = await arena_bundle(tmp_path, monkeypatch, fake=FakeDeepSeek())
    outside = tmp_path / "outside.json"
    outside.write_text("{}")
    outside.chmod(0o600)
    target = bundle.arena.provider_settings.keys_path
    if damage == "symlink":
        target.symlink_to(outside)
    elif damage == "hardlink":
        target.hardlink_to(outside)
    else:
        target.write_text("{}")
        target.chmod(0o644)
    try:
        async with client(bundle) as http:
            result = await http.post(URL, json=update(api_key=NEW_KEY))
            assert result.status_code == 503
            assert NEW_KEY not in result.text and str(tmp_path) not in result.text
        assert outside.read_text() == "{}"
    finally:
        await bundle.close()
