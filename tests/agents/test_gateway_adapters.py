"""Three native protocols, both tool profiles and security over real MockTransport."""

import asyncio
import json

import httpx2
import pytest
from pydantic import ValidationError
from tests.agents.gateway_support import CLASSES, KEY, GatewayAdapter, reply

from pkddz.agents import RetryableProviderError
from pkddz.agents.anthropic_agent import AnthropicProvider
from pkddz.agents.deepseek_agent import DeepSeekProvider
from pkddz.agents.gateway_profile import GatewayProfile
from pkddz.agents.gemini_agent import GeminiProvider
from pkddz.agents.openai_agent import OpenAIProvider
from pkddz.agents.sdk_json import SDKError


@pytest.mark.parametrize("protocol", CLASSES)
@pytest.mark.parametrize("profile", ["play-v1", "bid-v1"])
async def test_native_tool_roundtrip_preserves_history_and_exact_target(
    protocol, profile
):
    adapter = GatewayAdapter(protocol, profile)
    name = "get_rules"
    if profile == "bid-v1":
        name = "get_bid_rules"
    adapter.script.extend([(200, reply(protocol, name)), (200, reply(protocol, name))])
    try:
        incoming = adapter.request()
        first = await adapter.provider.complete(incoming)
        assert first.usage is not None and first.calls[0].name == name
        second = await adapter.provider.complete(adapter.continuation(incoming, first))
        assert second.calls[0].name == name and len(adapter.requests) == 2
        for request in adapter.requests:
            assert request.url.host == "www.heilovehei.com"
            assert not request.url.query
            assert request.headers["host"] == "www.heilovehei.com"
            assert KEY not in request.content.decode()
        check_native_history(adapter, first)
        assert KEY not in repr(adapter.config)
        assert not adapter.provider.session.cost
    finally:
        await adapter.provider.aclose()


def check_native_history(adapter, first):
    """Prove signatures and the protocol-specific result envelope survive."""
    body = adapter.body()
    if adapter.protocol == "responses":
        assert body["input"][-1]["type"] == "function_call_output"
        assert body["input"][-3]["type"] == "reasoning"
        assert first.usage.input_tokens == 10
    elif adapter.protocol == "messages":
        assert body["messages"][-2]["content"][0]["signature"] == "synthetic-signature"
        assert body["messages"][-1]["content"][0]["tool_use_id"] == "call-1"
        assert first.usage.input_tokens == 20
    else:
        assert (
            body["contents"][-2]["parts"][0]["thoughtSignature"]
            == "synthetic-signature"
        )
        assert "functionResponse" in body["contents"][-1]["parts"][0]


@pytest.mark.parametrize("protocol", CLASSES)
async def test_authentication_error_echo_never_escapes_or_retries(protocol):
    adapter = GatewayAdapter(protocol)
    adapter.script.append((401, {"error": {"message": "Authorization: Bearer " + KEY}}))
    try:
        with pytest.raises(SDKError) as error:
            await adapter.provider.complete(adapter.request())
        assert KEY not in str(error.value) and len(adapter.requests) == 1
        assert error.value.__context__ is None
    finally:
        await adapter.provider.aclose()


@pytest.mark.parametrize("protocol", CLASSES)
async def test_unknown_usage_and_success_echo_are_not_executable(protocol):
    adapter = GatewayAdapter(protocol)
    raw = reply(protocol)
    raw.pop("usage", None)
    raw.pop("usageMetadata", None)
    adapter.script.append((200, raw))
    try:
        response = await adapter.provider.complete(adapter.request())
        assert response.usage is None and not response.calls
        raw["echo"] = KEY
        adapter.script.append((200, raw))
        response = await adapter.provider.complete(adapter.request())
        assert not response.calls and KEY not in json.dumps(response.raw)
    finally:
        await adapter.provider.aclose()


@pytest.mark.parametrize("protocol", CLASSES)
async def test_timeout_and_cancel_have_no_hidden_retry(protocol):
    adapter = GatewayAdapter(protocol)
    adapter.script.append(httpx2.ReadTimeout("untrusted " + KEY))
    try:
        with pytest.raises(RetryableProviderError) as error:
            await adapter.provider.complete(adapter.request())
        assert KEY not in str(error.value) and len(adapter.requests) == 1
        entered, release = asyncio.Event(), asyncio.Event()

        async def wait(_request):
            entered.set()
            await release.wait()
            raise AssertionError("cancel must propagate")

        adapter.script.append(wait)
        task = asyncio.create_task(adapter.provider.complete(adapter.request()))
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert len(adapter.requests) == 2 and not adapter.provider.session.is_busy
    finally:
        await adapter.provider.aclose()


@pytest.mark.parametrize(
    "provider", [OpenAIProvider, AnthropicProvider, GeminiProvider, DeepSeekProvider]
)
async def test_official_factories_reject_gateway_keys_before_http(provider):
    adapter = GatewayAdapter("responses")
    try:
        with pytest.raises(ValueError, match="网关"):
            provider.preflight(adapter.config)
    finally:
        await adapter.provider.aclose()


@pytest.mark.parametrize(
    "url",
    [
        "http://api.openai.com",
        "http://www.heilovehei.com",
        "https://www.heilovehei.com/x",
        "https://user@www.heilovehei.com",
        "https://www.heilovehei.com#fragment",
    ],
)
def test_gateway_origin_requires_secure_explicit_configuration(url):
    with pytest.raises(ValidationError):
        GatewayProfile(base_url=url, protocol="responses", api_key=KEY)
