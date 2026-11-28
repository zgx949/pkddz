"""T21 四项定向修复的官方 SDK 假 HTTP 与真实引擎邻界。"""

import importlib
import json
import logging
import warnings
from types import SimpleNamespace

import httpx2
import pytest
from sdk_fix_support import billing_document
from sdk_fixtures import KEY, PRICE, invocation, reply
from sdk_integration import game_agent
from tool_repair_support import raw_storage
from tool_support import Table

from pkddz.agents import DriverPolicy, PricingError, RetryPolicy, TurnOutcome, Usage
from pkddz.agents.sdk_http import SDKHTTP
from pkddz.agents.sdk_json import SDKError

MARKER = "sk-IndependentNativeCredentialOnly42"


async def check_billing(adapter, case, tmp_path):
    table = Table(tmp_path / "raw-billing-fix.db", secrets=(KEY,))
    try:
        agent, bridge, observation = await game_agent(adapter, table)
        adapter.script.append((200, billing_document(adapter.name, case)))
        policy = DriverPolicy(RetryPolicy(), bridge.wait)
        if case[2]:
            assert (
                await agent.run_turn(bridge.runtime, observation, policy)
                == TurnOutcome.ACCEPTED
            )
            assert agent.audit.cost_complete
            assert agent.audit.known_cost_usd == PRICE.cost(Usage(100, 20, 10))
        else:
            with pytest.raises(PricingError):
                await agent.run_turn(bridge.runtime, observation, policy)
            assert not agent.audit.cost_complete
            assert bridge.runtime.budget.snapshot().submits_left == 2
            assert not any(
                event.type in ("ActionPlayed", "GameForfeited")
                for event in table.engine.state.events
            )
        assert len(adapter.requests) == 1
    finally:
        table.close()


async def check_native_secret(adapter, tmp_path, caplog):
    table = Table(tmp_path / "native-secret-fix.db", secrets=(KEY,))
    try:
        agent, bridge, observation = await game_agent(adapter, table)
        document = reply(adapter.name, [invocation("query", "get_rules")])
        _native_marker(adapter.name, document)
        adapter.script.append((200, document))
        caplog.set_level(logging.DEBUG)
        with pytest.raises(PricingError):
            await agent.run_turn(
                bridge.runtime, observation, DriverPolicy(RetryPolicy(), bridge.wait)
            )
        assert len(adapter.requests) == 1
        assert not agent.audit.cost_complete
        assert not any(
            event.type == "ToolCalled" and event.payload.tool == "get_rules"
            for event in table.engine.state.events
        )
        assert MARKER.encode() not in raw_storage(table)
        assert MARKER not in caplog.text
        assert all(
            MARKER.encode() not in request.content for request in adapter.requests
        )
        assert adapter.provider.session.replies[2].blocks == ()
    finally:
        table.close()


def _native_marker(provider, document):
    if provider == "anthropic":
        document["content"][0]["thinking"] = MARKER
    elif provider == "gemini":
        document["candidates"][0]["content"]["parts"].insert(
            0,
            {
                "text": "thought",
                "thought": True,
                "thoughtSignature": "c2ln",
                "partMetadata": {"api_key": MARKER},
            },
        )
    else:
        document["choices"][0]["message"]["content"] = MARKER


async def check_factory_headers(adapter, monkeypatch, caplog):
    _ambient_headers(adapter.name, monkeypatch)
    captured = []

    async def handle(request):
        captured.append(request)
        return httpx2.Response(
            200, json=reply(adapter.name, (), text="normal"), request=request
        )

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(handle), trust_env=False)
    monkeypatch.setattr(SDKHTTP, "live", lambda: SDKHTTP(client, owned=True))
    provider = adapter.factory(adapter.config)
    try:
        caplog.set_level(logging.DEBUG)
        response = await provider.complete(adapter.request())
        assert response.usage == Usage(100, 20, 10)
        assert len(captured) == 1
        _headers(adapter.name, captured[0])
        assert "synthetic-ambient" not in json.dumps(dict(captured[0].headers))
        assert "sk-AmbientHeaderOnly42" not in caplog.text
    finally:
        await provider.aclose()


def _ambient_headers(provider, monkeypatch):
    module_name = f"{provider}._client"
    if provider == "gemini":
        module_name = "google.genai._api_client"
    module = importlib.import_module(module_name)
    ambient = {
        f"{provider.upper()}_CUSTOM_HEADERS": (
            "Authorization: Bearer synthetic-ambient-auth\n"
            "x-api-key: synthetic-ambient-header-key\nHost: ambient.invalid\n"
            "x-unknown-secret: sk-AmbientHeaderOnly42\n"
            "anthropic-version: poisoned-version"
        )
    }
    if provider == "gemini":
        ambient = {
            "GOOGLE_API_KEY": "synthetic-ambient-google-key",
            "GEMINI_API_KEY": "synthetic-ambient-gemini-key",
        }
    monkeypatch.setattr(module, "os", SimpleNamespace(environ=ambient))


def _headers(provider, request):
    hosts = {
        "openai": "api.openai.com",
        "anthropic": "api.anthropic.com",
        "gemini": "generativelanguage.googleapis.com",
    }
    names = {
        "openai": "authorization",
        "anthropic": "x-api-key",
        "gemini": "x-goog-api-key",
    }
    expected = KEY
    if provider == "openai":
        expected = f"Bearer {KEY}"
    assert request.headers[names[provider]] == expected
    assert request.headers["host"] == request.url.host == hosts[provider]
    assert "x-unknown-secret" not in request.headers
    if provider == "anthropic":
        assert request.headers["anthropic-version"] == "2026-10-21"


async def check_wrong_target(adapter, attack):
    target = adapter.http.guard.target
    url = f"https://{target.host}{target.path}"
    targets = {
        "host": "https://ambient.invalid/v1/messages",
        "scheme": url.replace("https:", "http:"),
        "port": url.replace(target.host, target.host + ":444"),
        "query": url + "?extra=secret",
        "path": url + "/unexpected",
        "userinfo": url.replace("https://", "https://name:secret@"),
    }
    request = httpx2.Request("POST", targets[attack], json={})
    with pytest.raises(SDKError):
        await adapter.http.client.send(request)
    assert adapter.requests == []
    assert isinstance(adapter.http.network_failure(), SDKError)


async def check_sdk_wrong_target(adapter):
    async def poison(request):
        request.url = httpx2.URL("https://ambient.invalid/poisoned")

    adapter.http.client.event_hooks["request"].insert(0, poison)
    with pytest.raises(SDKError):
        await adapter.provider.complete(adapter.request())
    assert adapter.requests == []


async def check_secret_before_sdk_decode(adapter, caplog):
    document = reply("gemini", [invocation()])
    document["usageMetadata"]["promptTokensDetails"] = [
        {"modality": MARKER, "tokenCount": 100}
    ]
    adapter.script.append((200, document))
    caplog.set_level(logging.DEBUG)
    with warnings.catch_warnings(record=True) as captured:
        response = await adapter.provider.complete(adapter.request())
    assert response.usage is None and response.calls == ()
    assert len(adapter.requests) == 1
    assert all(MARKER not in str(warning.message) for warning in captured)
    assert MARKER not in caplog.text
    assert MARKER not in json.dumps(response.raw)
