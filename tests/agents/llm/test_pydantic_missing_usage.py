"""Missing gateway counters never invalidate a legal unlimited unpriced decision."""

import json
from dataclasses import replace

import httpx2
import pytest
from tests.agents.llm.gateway_support import GatewayAdapter, native_response, reply
from tests.agents.runtime.base_fixtures import PRICE

from pkddz.agents import ModelCallError, ModelUsageError, ProviderAdmissionError
from pkddz.agents.audit.agent_messages import TOOL_REMINDER
from pkddz.agents.llm.pydantic_provider import PydanticProvider

PROTOCOLS = ("chat_completions", "responses", "messages", "generateContent")


def budget_callback(limited):
    if limited is None:
        return None
    return lambda: limited


def missing_usage(protocol, variant):
    document = reply(protocol)
    key, input_key, output_key = {
        "chat_completions": ("usage", "prompt_tokens", "completion_tokens"),
        "responses": ("usage", "input_tokens", "output_tokens"),
        "messages": ("usage", "input_tokens", "output_tokens"),
        "generateContent": (
            "usageMetadata",
            "promptTokenCount",
            "candidatesTokenCount",
        ),
    }[protocol]
    if variant == "missing":
        document.pop(key)
    elif variant == "null":
        document[key] = None
    elif variant == "empty":
        document[key] = {}
    else:
        field = {"input": input_key, "output": output_key}[variant.split("-")[0]]
        if variant.endswith("-null"):
            document[key][field] = None
        else:
            document[key].pop(field)
    return document


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize(
    "variant",
    [
        "missing",
        "null",
        "empty",
        "input-missing",
        "input-null",
        "output-missing",
        "output-null",
    ],
)
async def test_unpriced_missing_or_partial_usage_keeps_legal_tools(protocol, variant):
    adapter = GatewayAdapter(protocol)
    adapter.script.append((200, missing_usage(protocol, variant)))
    try:
        result = await adapter.provider.complete(adapter.request())
        assert result.calls[0].name == "get_rules" and result.usage is None
        assert result.raw["parts"] and len(adapter.requests) == 1
    finally:
        await adapter.provider.aclose()


@pytest.mark.parametrize("limited", [False, True])
@pytest.mark.parametrize("variant", ["missing", "input-null", "output-missing"])
async def test_priced_deepseek_missing_usage_still_fails_closed(limited, variant):
    adapter = GatewayAdapter("chat_completions")
    config = replace(
        adapter.config,
        price=PRICE,
        gateway=None,
        base_url="https://api.deepseek.com",
        budget_limit_enabled=lambda: limited,
    )
    provider = PydanticProvider(config, adapter.protocol, adapter.http)
    adapter.script.append((200, missing_usage(adapter.protocol, variant)))
    try:
        with pytest.raises(ModelUsageError, match="缺少实际 usage"):
            await provider.complete(adapter.request())
        assert len(adapter.requests) == 1
    finally:
        await provider.aclose()


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("limited", [True, None])
async def test_unpriced_budget_enabled_rejects_before_sending(protocol, limited):
    adapter = GatewayAdapter(protocol)
    adapter.provider.config = replace(
        adapter.config, budget_limit_enabled=budget_callback(limited)
    )
    try:
        with pytest.raises(ProviderAdmissionError, match="预算"):
            await adapter.provider.complete(adapter.request())
        assert not adapter.requests
    finally:
        await adapter.provider.aclose()


@pytest.mark.parametrize("protocol", PROTOCOLS)
async def test_explicit_zero_counter_is_not_a_missing_field(protocol):
    adapter = GatewayAdapter(protocol)
    document = reply(protocol)
    key, output_key = {
        "chat_completions": ("usage", "completion_tokens"),
        "responses": ("usage", "output_tokens"),
        "messages": ("usage", "output_tokens"),
        "generateContent": ("usageMetadata", "candidatesTokenCount"),
    }[protocol]
    document[key][output_key] = 0
    adapter.script.append((200, document))
    try:
        result = await adapter.provider.complete(adapter.request())
        assert result.calls and result.usage.output_tokens == 0
    finally:
        await adapter.provider.aclose()


def text_reply(protocol, content):
    document = missing_usage(protocol, "missing")
    if protocol == "messages":
        document["content"] = [{"type": "text", "text": content}]
    else:
        document["choices"][0]["message"] = {"role": "assistant", "content": content}
    return document


@pytest.mark.parametrize("protocol", ["chat_completions", "messages"])
@pytest.mark.parametrize("content", ["", "   ", "继续思考"])
async def test_unpriced_missing_usage_requires_content_and_honors_tool_reminder(
    protocol,
    content,
):
    adapter = GatewayAdapter(protocol)
    document = text_reply(protocol, content)
    adapter.script.append((200, document))
    try:
        request = adapter.request()
        if content.strip():
            result = await adapter.provider.complete(request)
            assert result.text == content and result.usage is None
            request = replace(
                request, messages=({"role": "user", "content": TOOL_REMINDER},)
            )
            adapter.script.append((200, document))
        with pytest.raises(ModelCallError, match="工具调用"):
            await adapter.provider.complete(request)
    finally:
        await adapter.provider.aclose()


@pytest.mark.parametrize("protocol", ["generateContent", "messages"])
async def test_unpriced_missing_usage_does_not_accept_invalid_tool_arguments(protocol):
    adapter = GatewayAdapter(protocol)
    document = missing_usage(adapter.protocol, "missing")
    if protocol == "messages":
        document["content"][-1].update(name="submit_action", input={"cards": None})
    else:
        part = document["candidates"][0]["content"]["parts"][0]
        part["functionCall"] = {"name": "submit_action", "args": {"cards": None}}
    adapter.script.append((200, document))
    try:
        with pytest.raises(ModelCallError, match="工具格式错误"):
            await adapter.provider.complete(adapter.request())
    finally:
        await adapter.provider.aclose()


@pytest.mark.parametrize("limited", [False, True, None])
@pytest.mark.parametrize(
    "variant", ["missing", "null", "empty", "input-missing", "output-missing"]
)
async def test_priced_messages_missing_usage_always_fails_closed(limited, variant):
    adapter = GatewayAdapter("messages")
    config = replace(
        adapter.config, price=PRICE, budget_limit_enabled=budget_callback(limited)
    )
    provider = PydanticProvider(config, adapter.protocol, adapter.http)
    adapter.script.append((200, missing_usage(adapter.protocol, variant)))
    try:
        with pytest.raises(ModelUsageError, match="缺少实际 usage"):
            await provider.complete(adapter.request())
        assert len(adapter.requests) == 1
    finally:
        await provider.aclose()


@pytest.mark.parametrize("priced", [False, True])
async def test_messages_explicit_all_zero_usage_is_known(priced):
    adapter = GatewayAdapter("messages")
    if priced:
        adapter.provider.config = replace(
            adapter.config, price=PRICE, budget_limit_enabled=lambda: True
        )
    document = reply(adapter.protocol)
    document["usage"] = {"input_tokens": 0, "output_tokens": 0}
    adapter.script.append((200, document))
    try:
        result = await adapter.provider.complete(adapter.request())
        assert (
            result.calls
            and result.usage.input_tokens == result.usage.output_tokens == 0
        )
        assert result.raw["metadata"]["pkddz_usage_complete"] is True
    finally:
        await adapter.provider.aclose()


def messages_usage_response(request, document, variant, target=None):
    """Mutate original raw SSE evidence, preserving every signed/content event."""
    response = document
    if not isinstance(response, httpx2.Response):
        response = native_response("messages", request, 200, document)
    lines = [usage_line(line, variant, target) for line in response.text.splitlines()]
    return httpx2.Response(
        200,
        request=request,
        text="\n".join(lines) + "\n",
        headers={"content-type": "text/event-stream"},
    )


def usage_line(line, variant, target):
    if not line.startswith("data: "):
        return line
    event = json.loads(line[6:])
    if target is not None and event["type"] != target:
        return line
    holder = event.get("message", event)
    if "usage" in holder:
        mutate_usage(holder, variant)
    return "data: " + json.dumps(event)


def mutate_usage(holder, variant):
    if variant == "missing":
        holder.pop("usage")
    elif variant == "null":
        holder["usage"] = None
    elif variant == "empty":
        holder["usage"] = {}
    elif variant == "split":
        holder["usage"] = {"output_tokens": holder["usage"]["output_tokens"]}
    else:
        field = variant.removesuffix("-null")
        if variant.endswith("-null"):
            holder["usage"][field] = None
        else:
            holder["usage"].pop(field)


@pytest.mark.parametrize("target", ["message_start", "message_delta"])
@pytest.mark.parametrize(
    "variant", ["missing", "null", "empty", "output_tokens", "input_tokens-null"]
)
async def test_messages_each_raw_usage_event_is_checked(target, variant):
    adapter = GatewayAdapter("messages")

    async def handle(request):
        return messages_usage_response(request, reply("messages"), variant, target)

    adapter.script.append(handle)
    try:
        result = await adapter.provider.complete(adapter.request())
        assert result.calls and result.usage is None
        assert result.raw["usage"]["unmeasured_requests"] == 1
    finally:
        await adapter.provider.aclose()


async def test_messages_standard_split_usage_keeps_real_counts():
    adapter = GatewayAdapter("messages")

    async def handle(request):
        return messages_usage_response(
            request, reply("messages"), "split", "message_delta"
        )

    adapter.script.append(handle)
    try:
        result = await adapter.provider.complete(adapter.request())
        assert result.usage.input_tokens == 20 and result.usage.output_tokens == 2
        assert result.usage.cached_input_tokens == 3
    finally:
        await adapter.provider.aclose()


async def test_messages_budget_enabled_during_response_rejects_missing_usage():
    adapter = GatewayAdapter("messages")
    enabled = [False]
    adapter.provider.config = replace(
        adapter.config, budget_limit_enabled=lambda: enabled[0]
    )

    async def handle(request):
        enabled[0] = True
        return messages_usage_response(request, reply("messages"), "missing")

    adapter.script.append(handle)
    try:
        with pytest.raises(ModelUsageError, match="缺少实际 usage"):
            await adapter.provider.complete(adapter.request())
    finally:
        await adapter.provider.aclose()


async def test_messages_unknown_usage_preserves_signed_thinking_and_tool_history():
    adapter = GatewayAdapter("messages")
    document = missing_usage(adapter.protocol, "missing")
    adapter.script.extend([(200, document)] * 2)
    try:
        incoming = adapter.request()
        result = await adapter.provider.complete(incoming)
        assert result.usage is None and result.raw["thinking"] == "private reasoning"
        second = await adapter.provider.complete(adapter.continuation(incoming, result))
        assert second.calls and second.usage is None
        content = adapter.body()["messages"][-2]["content"]
        assert any(part.get("signature") == "synthetic-signature" for part in content)
        assert any(part.get("id") == result.calls[0].call_id for part in content)
    finally:
        await adapter.provider.aclose()
