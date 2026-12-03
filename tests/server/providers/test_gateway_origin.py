"""Offline selected-file origin validation, snapshot loading and key binding."""

import os
from dataclasses import replace

import httpx2
import pytest
from tests.agents.llm.gateway_support import KEY, GatewayAdapter, reply
from tests.server.providers.gateway_support import private_gateway

from pkddz.agents import AgentIdentity
from pkddz.agents.llm.pydantic_provider import PydanticProvider
from pkddz.engine import Seat
from pkddz.server.arena.arena_config import ArenaConfig
from pkddz.server.budget.arena_cost import ArenaLedger
from pkddz.server.providers.gateway_config import (
    MODELS,
    GatewayConfig,
    GatewayCredentials,
)
from pkddz.server.providers.gateway_provider import GatewayModels
from pkddz.server.providers.provider_models import ProviderUpdates
from pkddz.server.providers.provider_settings import ProviderSettings


@pytest.mark.parametrize(
    "origin",
    [
        "",
        "http://public.example",
        "http://127.0.0.1",
        "http://localhost",
        "https://user@unit.example",
        "https://user:pass@unit.example",
        "https://unit.example?",
        "https://unit.example?q=secret",
        "https://unit.example#",
        "https://unit.example#fragment",
        "https://unit.example/x",
        "https://unit.example/v1",
        "https://unit.example//",
        "https://unit.example/%2f",
        "https://unit.example:0",
        "https://unit.example:65536",
        "https://unit.example:",
        "https:///missing",
        "ftp://unit.example",
        "https://unit.example\\evil",
        "https://unit.example/../",
    ],
)
def test_invalid_selected_origin_fails_closed(tmp_path, origin):
    path = private_gateway(tmp_path)
    path.write_text("SUB2API_BASE_URL=" + origin + "\nSUB2API_CODEX_API_KEY=" + KEY)
    with pytest.raises(ValueError, match="origin") as error:
        GatewayCredentials(GatewayConfig(env_file=path))
    assert KEY not in str(error.value) and str(path) not in str(error.value)


@pytest.mark.parametrize("name", ["SUB2API_BASE_URL", "SUB2API_CODEX_API_KEY", "OTHER"])
@pytest.mark.parametrize("empty", [False, True])
def test_duplicate_variables_including_empty_values_are_rejected(tmp_path, name, empty):
    path = private_gateway(tmp_path)
    value = "duplicate"
    if empty:
        value = ""
    path.write_text(path.read_text() + f"\n{name}={value}\n{name}={value}\n")
    with pytest.raises(ValueError, match="变量重复"):
        GatewayCredentials(GatewayConfig(env_file=path))


def test_legacy_manifest_loads_one_snapshot_with_normalized_origin(
    tmp_path, monkeypatch
):
    path = private_gateway(tmp_path)
    path.write_text(
        path.read_text().replace(
            "https://gateway.example", "https://TRUSTED.unit.example:443/"
        )
    )
    config = GatewayConfig.model_validate(
        {"env_file": path.name}, context={"base": path.parent}
    )
    opened = []
    original = os.open

    def selected_open(*args):
        opened.append(args)
        return original(*args)

    monkeypatch.setattr(os, "open", selected_open)
    credentials = GatewayCredentials(config)
    assert credentials.origin == "https://trusted.unit.example"
    assert set(credentials.keys) == {"openai", "claude", "gemini"}
    assert len(opened) == 1 and opened[0][1] & os.O_NOFOLLOW
    assert credentials.keys["openai"].get_secret_value() == KEY + "-CODEX"


def test_no_config_or_missing_origin_never_falls_back_to_env(tmp_path, monkeypatch):
    path = private_gateway(tmp_path)
    monkeypatch.setenv("SUB2API_BASE_URL", "https://ambient.unit.example")
    monkeypatch.setenv("SUB2API_CODEX_API_KEY", "synthetic-ambient-forbidden")
    credentials = GatewayCredentials(None)
    assert credentials.origin is None and credentials.keys == {}
    path.write_text("SUB2API_CODEX_API_KEY=" + KEY)
    with pytest.raises(ValueError, match="origin"):
        GatewayCredentials(GatewayConfig(env_file=path))
    path.unlink()
    with pytest.raises(ValueError, match="origin"):
        GatewayCredentials(GatewayConfig(env_file=path))


@pytest.mark.parametrize(
    "kind,protocol,suffix",
    [
        ("openai", "responses", "CODEX"),
        ("claude", "messages", "CLAUDE"),
        ("gemini", "generateContent", "GEMINI"),
    ],
)
async def test_clients_and_settings_use_selected_origin_and_only_their_key(
    tmp_path, kind, protocol, suffix
):
    path = private_gateway(tmp_path)
    path.write_text(
        path.read_text().replace("gateway.example", "trusted.unit.example:9443")
    )
    arena = ArenaConfig(
        ledger_path=tmp_path / "ledger.json",
        gateway={"env_file": path},
        budget_limit_enabled=False,
    )
    ledger = ArenaLedger(arena)
    models = GatewayModels(arena.gateway, ledger)
    identity = AgentIdentity("gateway", Seat(2), "physical-2", MODELS[kind])
    config = models.config(identity, kind, "play-v1")
    settings = ProviderSettings(arena, None)
    adapter = GatewayAdapter(protocol)
    adapter.script.append((200, reply(protocol)))
    http = httpx2.AsyncClient(
        transport=httpx2.MockTransport(adapter.handle), timeout=60
    )
    provider = PydanticProvider(config, protocol, http)
    try:
        incoming = replace(
            adapter.request(), model_id=MODELS[kind], params=config.params
        )
        await provider.complete(incoming)
        assert settings.current[kind].base_url == config.gateway.base_url
        request = adapter.requests[0]
        assert request.url.host == "trusted.unit.example" and request.url.port == 9443
        header = "authorization"
        if kind == "gemini":
            header = "x-goog-api-key"
        assert request.headers[header].endswith(KEY + "-" + suffix)
        assert len(adapter.requests) == 1
    finally:
        await provider.aclose()
        await adapter.provider.aclose()
        ledger.close()


@pytest.mark.parametrize(
    "field,value",
    [
        ("base_url", "https://other.unit.example"),
        ("model_id", "other-model"),
    ],
)
def test_new_target_without_new_key_is_unconfigured_and_survives_restart(
    tmp_path, field, value
):
    path = private_gateway(tmp_path)
    arena = ArenaConfig(
        ledger_path=tmp_path / "ledger.json", gateway={"env_file": path}
    )
    settings = ProviderSettings(arena, None)
    selected = settings.current["openai"]
    change = {
        "kind": "openai",
        "model_id": selected.model_id,
        "base_url": selected.base_url,
        field: value,
    }
    settings.update(ProviderUpdates.model_validate({"providers": [change]}))
    assert settings.current["openai"].api_key is None
    assert ProviderSettings(arena, None).current["openai"].api_key is None
    assert "openai" not in settings.available()


def test_no_gateway_is_publicly_unconfigured_and_cross_protocol_selection_rejected(
    tmp_path,
):
    arena = ArenaConfig(ledger_path=tmp_path / "ledger.json")
    settings = ProviderSettings(arena, None)
    assert all(
        item["base_url"] == "" and not item["configured"]
        for item in settings.public()["providers"][1:]
    )
    ledger = ArenaLedger(arena)
    models = GatewayModels(None, ledger)
    identity = AgentIdentity("gateway", Seat(2), "physical-2", MODELS["openai"])
    try:
        with pytest.raises(ValueError, match="尚未配置"):
            models.config(identity, "openai", "play-v1")
        with pytest.raises(ValueError, match="尚未配置"):
            models.config(identity, "openai", "play-v1", settings.current["claude"])
    finally:
        ledger.close()
