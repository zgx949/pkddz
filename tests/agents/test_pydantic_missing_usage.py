"""Missing gateway counters never invalidate a legal unlimited unpriced decision."""

from dataclasses import replace

import pytest
from tests.agents.base_fixtures import PRICE
from tests.agents.gateway_support import GatewayAdapter, reply

from pkddz.agents import ModelCallError, ModelUsageError, ProviderAdmissionError
from pkddz.agents.agent_messages import TOOL_REMINDER
from pkddz.agents.pydantic_provider import PydanticProvider

PROTOCOLS = ("chat_completions", "responses", "generateContent")


def missing_usage(protocol, variant):
    document = reply(protocol)
    key, input_key, output_key = {
        "chat_completions": ("usage", "prompt_tokens", "completion_tokens"),
        "responses": ("usage", "input_tokens", "output_tokens"),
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
    ["missing", "null", "input-missing", "input-null", "output-missing", "output-null"],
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


async def test_unpriced_budget_enabled_rejects_before_sending():
    adapter = GatewayAdapter("generateContent")
    adapter.provider.config = replace(adapter.config, budget_limit_enabled=lambda: True)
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
        "generateContent": ("usageMetadata", "candidatesTokenCount"),
    }[protocol]
    document[key][output_key] = 0
    adapter.script.append((200, document))
    try:
        result = await adapter.provider.complete(adapter.request())
        assert result.calls and result.usage.output_tokens == 0
    finally:
        await adapter.provider.aclose()


@pytest.mark.parametrize("content", ["", "   ", "继续思考"])
async def test_unpriced_missing_usage_requires_content_and_honors_tool_reminder(
    content,
):
    adapter = GatewayAdapter("chat_completions")
    document = missing_usage(adapter.protocol, "missing")
    document["choices"][0]["message"] = {"role": "assistant", "content": content}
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


async def test_unpriced_missing_usage_does_not_accept_invalid_tool_arguments():
    adapter = GatewayAdapter("generateContent")
    document = missing_usage(adapter.protocol, "missing")
    part = document["candidates"][0]["content"]["parts"][0]
    part["functionCall"] = {"name": "submit_action", "args": {"cards": None}}
    adapter.script.append((200, document))
    try:
        with pytest.raises(ModelCallError, match="工具格式错误"):
            await adapter.provider.complete(adapter.request())
    finally:
        await adapter.provider.aclose()
