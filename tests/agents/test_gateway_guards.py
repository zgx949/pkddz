"""Gateway calls cannot read SDK ambient credentials or escape the final send guard."""

import importlib
import json
from types import SimpleNamespace

import pytest
from tests.agents.gateway_support import CLASSES, KEY, GatewayAdapter, reply

from pkddz.agents import RetryableProviderError, sdk_config
from pkddz.agents.sdk_json import SDKError
from pkddz.store import REDACTED, redact_dialogue


class NoAmbient:
    """Fail the test if any SDK tries to read an ambient credential."""

    def get(self, *_args):
        """The explicit gateway profile must supply every authentication value."""
        raise AssertionError("ambient credential lookup forbidden")


def forbidden_ambient():
    """google-genai's unconditional environment lookup must never be invoked."""
    raise AssertionError("ambient Google credentials forbidden")


@pytest.mark.parametrize("protocol", CLASSES)
async def test_gateway_does_not_construct_sdk_ambient_fallback(protocol, monkeypatch):
    environment = SimpleNamespace(environ=NoAmbient())
    monkeypatch.setattr(sdk_config, "os", environment)
    monkeypatch.setattr(importlib.import_module("openai._client"), "os", environment)
    monkeypatch.setattr(importlib.import_module("anthropic._client"), "os", environment)
    monkeypatch.setattr(
        importlib.import_module("google.genai._api_client"),
        "get_env_api_key",
        forbidden_ambient,
    )
    adapter = GatewayAdapter(protocol)
    adapter.script.append((200, reply(protocol)))
    try:
        response = await adapter.provider.complete(adapter.request())
        assert response.calls and len(adapter.requests) == 1
        request = adapter.requests[0]
        expected = {
            "responses": "authorization",
            "messages": "x-api-key",
            "generateContent": "x-goog-api-key",
        }[protocol]
        assert KEY in request.headers[expected]
        assert response.raw["_gateway"]["transport"] == "native_http"
    finally:
        await adapter.provider.aclose()


@pytest.mark.parametrize(
    "url",
    [
        "https://api.openai.com/v1/responses",
        "https://www.heilovehei.com/v1/messages",
        "https://www.heilovehei.com/v1/responses?key=forbidden",
    ],
)
async def test_late_hook_cannot_retarget_or_leak_key(url):
    adapter = GatewayAdapter("responses")

    async def tamper(request):
        request.url = request.url.__class__(url)

    adapter.http.client.event_hooks["request"].append(tamper)
    try:
        with pytest.raises(SDKError, match="发送门"):
            await adapter.provider.complete(adapter.request())
        assert not adapter.requests
    finally:
        await adapter.provider.aclose()


async def test_early_hook_cannot_replace_exact_protocol_path_with_encoded_alias():
    adapter = GatewayAdapter("responses")

    async def tamper(request):
        request.url = request.url.__class__("https://www.heilovehei.com/v1/%72esponses")

    adapter.http.client.event_hooks["request"].insert(0, tamper)
    try:
        with pytest.raises(SDKError, match="发送门"):
            await adapter.provider.complete(adapter.request())
        assert not adapter.requests
    finally:
        await adapter.provider.aclose()


@pytest.mark.parametrize("protocol", CLASSES)
async def test_redirect_does_not_follow_or_retry(protocol):
    adapter = GatewayAdapter(protocol)
    adapter.script.append((302, {"location": "https://api.openai.com"}))
    try:
        with pytest.raises(SDKError):
            await adapter.provider.complete(adapter.request())
        assert len(adapter.requests) == 1 and not adapter.http.client.follow_redirects
    finally:
        await adapter.provider.aclose()


@pytest.mark.parametrize("protocol", CLASSES)
async def test_native_overload_classification_has_one_sanitized_attempt(protocol):
    adapter = GatewayAdapter(protocol)
    adapter.script.append((529, {"error": {"message": KEY}}))
    try:
        with pytest.raises(RetryableProviderError) as error:
            await adapter.provider.complete(adapter.request())
        expected = "5xx"
        if protocol == "messages":
            expected = "overloaded"
        assert error.value.kind.value == expected
        assert KEY not in str(error.value) and len(adapter.requests) == 1
    finally:
        await adapter.provider.aclose()


@pytest.mark.parametrize("header", ["authorization", "x-api-key", "x-goog-api-key"])
def test_director_recursively_redacts_native_auth_headers(header):
    raw = {
        "headers": {header: KEY},
        "pairs": [[header, KEY]],
        "nested": json.dumps({header: KEY}),
        "text": header + "=" + KEY,
    }
    safe = redact_dialogue(raw)
    assert KEY not in json.dumps(safe) and REDACTED in json.dumps(safe)
