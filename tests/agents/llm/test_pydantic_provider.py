import asyncio
import json
from dataclasses import replace

import httpx2
import pytest
from pydantic_ai.messages import ModelResponse, ThinkingPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.usage import RequestUsage
from tests.agents.llm.gateway_support import KEY, GatewayAdapter, reply

from pkddz.agents import ModelCallError, ProviderAdmissionError, RetryableProviderError
from pkddz.agents.llm.pydantic_models import create_http_client
from pkddz.agents.llm.pydantic_provider import PydanticProvider

PROTOCOLS = ("chat_completions", "responses", "messages", "generateContent")


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("profile", ["bid-v1", "play-v1"])
async def test_native_tools_usage_reasoning_and_history(protocol, profile):
    adapter = GatewayAdapter(protocol, profile)
    name = "get_rules"
    if profile == "bid-v1":
        name = "get_bid_rules"
    document = reply(protocol, name)
    if protocol == "generateContent":
        document["candidates"][0]["content"]["parts"].insert(
            0, {"thought": True, "text": "private reasoning"}
        )
    adapter.script.extend([(200, document)] * 2)
    try:
        incoming = adapter.request()
        first = await adapter.provider.complete(incoming)
        assert first.calls[0].name == name
        assert first.usage.output_tokens == 2
        assert first.usage.input_tokens >= 10
        if protocol == "chat_completions":
            assert first.usage.cached_input_tokens == 3
        assert first.raw["parts"]
        assert "private reasoning" in json.dumps(first.raw)
        assert first.raw["thinking"] == "private reasoning"
        continuation = adapter.continuation(incoming, first)
        second = await adapter.provider.complete(continuation)
        assert second.calls[0].name == name and len(adapter.requests) == 2
        body = adapter.body()
        _routing(adapter, incoming, body)
        if protocol == "messages":
            assert first.usage.cached_input_tokens == 3
            assert "private reasoning" in json.dumps(first.raw)
    finally:
        await adapter.provider.aclose()


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("status", [400, 408, 429, 503])
async def test_real_error_message_type_code_are_sanitized(protocol, status):
    adapter = GatewayAdapter(protocol)
    detail = (
        "Input rejected. "
        + KEY
        + " Authorization: Bearer leaked-token /tmp/private.env"
    )
    adapter.script.append(
        (
            status,
            {
                "error": {
                    "type": "invalid_request_error",
                    "code": "content_filter",
                    "message": detail,
                }
            },
        )
    )
    expected = ModelCallError
    if status != 400:
        expected = RetryableProviderError
    try:
        with pytest.raises(expected) as caught:
            await adapter.provider.complete(adapter.request())
        text = str(caught.value)
        assert f"HTTP {status}" in text and "Input rejected" in text
        assert "content_filter" in text and "invalid_request_error" in text
        assert KEY not in text and "leaked-token" not in text
        assert "private.env" not in text and len(text) <= 300
        assert caught.value.__context__ is None
        assert len(adapter.requests) == 1
    finally:
        await adapter.provider.aclose()


@pytest.mark.parametrize("protocol", PROTOCOLS)
async def test_network_timeout_is_single_attempt_and_next_call_can_recover(protocol):
    adapter = GatewayAdapter(protocol)
    adapter.script.extend(
        [httpx2.ReadTimeout("upstream timeout"), (200, reply(protocol))]
    )
    try:
        with pytest.raises(RetryableProviderError, match=r"(?i)time"):
            await adapter.provider.complete(adapter.request())
        assert len(adapter.requests) == 1
        result = await adapter.provider.complete(adapter.request())
        assert result.calls and len(adapter.requests) == 2
    finally:
        await adapter.provider.aclose()


async def test_function_model_injection_and_budget_admission():
    adapter = GatewayAdapter("responses")
    model = FunctionModel(_function)
    provider = PydanticProvider(adapter.config, "responses", adapter.http, model=model)
    try:
        response = await provider.complete(adapter.request())
        assert response.calls[0].name == "get_rules"
        assert response.usage.input_tokens == 5
        assert "only own thinking" in json.dumps(response.raw)
        provider.config = replace(adapter.config, budget_limit_enabled=lambda: True)
        with pytest.raises(ProviderAdmissionError, match="预算"):
            await provider.complete(adapter.request())
        assert not adapter.requests
    finally:
        await provider.aclose()


def _function(_messages, _info):
    return ModelResponse(
        parts=[
            ThinkingPart("only own thinking"),
            ToolCallPart("get_rules", {}, "tool"),
        ],
        usage=RequestUsage(input_tokens=5, output_tokens=2),
    )


async def test_structural_tool_fault_keeps_actual_usage_before_local_fallback():
    adapter = GatewayAdapter("responses")
    provider = PydanticProvider(
        adapter.config, "responses", adapter.http, model=FunctionModel(_bad_shape)
    )
    try:
        with pytest.raises(ModelCallError) as caught:
            await provider.complete(adapter.request())
        assert caught.value.usage.input_tokens == 5
        assert caught.value.usage.output_tokens == 2
        assert not adapter.requests
    finally:
        await provider.aclose()


def _bad_shape(_messages, _info):
    return ModelResponse(
        parts=[ToolCallPart("submit_action", {"cards": None}, "tool")],
        usage=RequestUsage(input_tokens=5, output_tokens=2),
    )


def _routing(adapter, incoming, body):
    protocol = adapter.protocol
    assert adapter.requests[-1].url.host == "gateway.example"
    if protocol == "generateContent":
        assert incoming.model_id in adapter.requests[-1].url.path
        assert body["generationConfig"]["thinkingConfig"] == {
            "thinking_level": "MINIMAL"
        }
    else:
        assert body["model"] == incoming.model_id
    if protocol == "responses":
        assert body["store"] is False and "previous_response_id" not in body
        assert body["reasoning"]["effort"] == "low"
    if protocol == "messages":
        assert body["stream"] is True


@pytest.mark.parametrize("protocol", PROTOCOLS)
async def test_explicit_credentials_beat_conflicting_environment(monkeypatch, protocol):
    for variable in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.setenv(variable, "wrong-ambient-key")
    adapter = GatewayAdapter(protocol)
    adapter.script.append((200, reply(protocol)))
    try:
        await adapter.provider.complete(adapter.request())
        header = "authorization"
        if protocol == "generateContent":
            header = "x-goog-api-key"
        value = adapter.requests[0].headers[header]
        assert value in (KEY, "Bearer " + KEY)
    finally:
        await adapter.provider.aclose()


async def test_owned_http_client_rejects_environment_proxy_and_redirects(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9999")
    http = create_http_client()
    try:
        assert not http._trust_env and not http.follow_redirects
        assert http.timeout == httpx2.Timeout(60, connect=10, write=10, pool=10)
    finally:
        await http.aclose()


@pytest.mark.parametrize("protocol", PROTOCOLS)
async def test_owned_client_caps_final_native_request_timeouts(protocol):
    adapter = GatewayAdapter(protocol)
    http = create_http_client()
    await http._transport.aclose()
    http._transport = httpx2.MockTransport(adapter.handle)
    provider = PydanticProvider(adapter.config, protocol, http)
    adapter.script.append((200, reply(protocol)))
    try:
        await provider.complete(adapter.request())
        assert len(adapter.requests) == 1
        assert adapter.requests[0].extensions["timeout"] == {
            "connect": 10.0,
            "read": 60.0,
            "write": 10.0,
            "pool": 10.0,
        }
    finally:
        await provider.aclose()
        await adapter.provider.aclose()


@pytest.mark.parametrize(
    ("timeout", "expected"),
    [
        (120.0, {"connect": 10.0, "read": 60.0, "write": 10.0, "pool": 10.0}),
        (None, {"connect": 10.0, "read": 60.0, "write": 10.0, "pool": 10.0}),
        (0.5, {"connect": 0.5, "read": 0.5, "write": 0.5, "pool": 0.5}),
        (
            httpx2.Timeout(3, connect=2, write=1, pool=0),
            {"connect": 2, "read": 3, "write": 1, "pool": 0},
        ),
        (
            httpx2.Timeout(100, connect=2, write=None, pool=4),
            {"connect": 2, "read": 60.0, "write": 10.0, "pool": 4},
        ),
    ],
)
async def test_owned_client_preserves_shorter_explicit_request_timeouts(
    timeout, expected
):
    async def handle(request):
        assert request.extensions["timeout"] == expected
        return httpx2.Response(200, request=request)

    http = create_http_client()
    await http._transport.aclose()
    http._transport = httpx2.MockTransport(handle)
    try:
        response = await http.get("https://timeout.unit.example", timeout=timeout)
        assert response.status_code == 200
    finally:
        await http.aclose()


@pytest.mark.parametrize("protocol", PROTOCOLS)
async def test_malformed_native_tool_arguments_are_sanitized_format_faults(protocol):
    adapter = GatewayAdapter(protocol)
    document = reply(protocol)
    invalid = '{"bad": "' + KEY
    _invalid_arguments(protocol, document, invalid)
    adapter.script.append((200, document))
    try:
        with pytest.raises(ModelCallError) as caught:
            await adapter.provider.complete(adapter.request())
        assert KEY not in str(caught.value) and len(adapter.requests) == 1
    finally:
        await adapter.provider.aclose()


@pytest.mark.parametrize("protocol", PROTOCOLS)
async def test_dynamic_versioned_base_uses_one_native_protocol_path(protocol):
    adapter = GatewayAdapter(protocol)
    target = "https://configured.unit.example:9443/v1beta"
    gateway = adapter.config.gateway
    if gateway is not None:
        gateway = gateway.model_copy(update={"base_url": target})
    config = replace(adapter.config, base_url=target, gateway=gateway)
    provider = PydanticProvider(config, protocol, adapter.http)
    adapter.script.append((200, reply(protocol)))
    paths = {
        "chat_completions": "/v1/chat/completions",
        "responses": "/v1/responses",
        "messages": "/v1/messages",
        "generateContent": "/v1beta/models/synthetic-model:generateContent",
    }
    try:
        await provider.complete(adapter.request())
        url = adapter.requests[0].url
        assert url.host == "configured.unit.example" and url.port == 9443
        assert url.path == paths[protocol]
    finally:
        await provider.aclose()


@pytest.mark.parametrize("protocol", PROTOCOLS)
async def test_local_transport_programming_fault_is_never_a_model_fallback(protocol):
    adapter = GatewayAdapter(protocol)
    adapter.script.append(RuntimeError("synthetic local transport bug"))
    try:
        with pytest.raises(RuntimeError) as caught:
            await adapter.provider.complete(adapter.request())
        assert not isinstance(caught.value, (ModelCallError, RetryableProviderError))
        assert len(adapter.requests) == 1
    finally:
        await adapter.provider.aclose()


@pytest.mark.parametrize("protocol", PROTOCOLS)
async def test_late_http_error_after_swallowed_cancel_stays_cancelled(protocol):
    adapter = GatewayAdapter(protocol)
    entered, release = asyncio.Event(), asyncio.Event()

    async def late(request):
        entered.set()
        try:
            await release.wait()
        except asyncio.CancelledError:
            await release.wait()
        return httpx2.Response(
            400,
            request=request,
            json={
                "error": {
                    "type": "content_filter",
                    "message": "Rejected " + KEY,
                }
            },
        )

    adapter.script.append(late)
    task = asyncio.create_task(adapter.provider.complete(adapter.request()))
    try:
        await entered.wait()
        task.cancel()
        await asyncio.sleep(0)
        release.set()
        with pytest.raises(asyncio.CancelledError) as caught:
            await task
        assert "HTTP 400" in str(caught.value.__notes__)
        assert KEY not in str(caught.value.__notes__)
        assert task.cancelled() and len(adapter.requests) == 1
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)
        await adapter.provider.aclose()


def _invalid_arguments(protocol, document, invalid):
    if protocol == "chat_completions":
        document["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"] = (
            invalid
        )
    elif protocol == "responses":
        document["output"][-1]["arguments"] = invalid
    elif protocol == "messages":
        document["content"][-1]["input"] = invalid
    else:
        document["candidates"][0]["content"]["parts"][0]["functionCall"]["args"] = (
            invalid
        )
