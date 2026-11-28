"""三家共享的 T21 离线契约测试，经官方客户端请求序列化及响应模型。"""

import asyncio
import json
from dataclasses import replace
from decimal import Decimal

import httpx2
import pytest
from sdk_fixtures import KEY, PRICE, continued, invocation, reply
from sdk_transport_support import TrackedTransport

from pkddz.agents.agent_cost import Usage
from pkddz.agents.agent_types import ProviderFailure, RetryableProviderError
from pkddz.agents.sdk_http import SDKHTTP
from pkddz.agents.sdk_json import SDKError


async def test_sdk_serializes_native_tools_text_calls_and_results(adapter):
    adapter.enqueue(
        [invocation("one"), invocation("two", "get_card_counter")], text="先查规则"
    )
    request = adapter.request()
    response = await adapter.provider.complete(request)
    assert response.text == "先查规则"
    assert len(response.calls) == 2
    assert response.usage == Usage(100, 20, 10)
    assert PRICE.cost(response.usage) == Decimal("0.000345")
    assert len(adapter.requests) == 1
    first = adapter.body()
    if adapter.name != "gemini":
        assert first["model"] == request.model_id
    _assert_schema(adapter, first)
    adapter.enqueue(text="已收到两个结果")
    next_response = await adapter.provider.complete(continued(request, response))
    assert next_response.text == "已收到两个结果"
    _assert_history(adapter, adapter.body())
    assert "_adapter_call_id" not in json.dumps(adapter.body())
    assert KEY not in json.dumps(response.raw)


def _assert_schema(adapter, body):
    if adapter.name == "gemini":
        declarations = body["tools"][0]["functionDeclarations"]
        expected = adapter.provider.session.tools[0]["functionDeclarations"]
        assert len(declarations) == len(expected) == 5
        assert [_sdk_declaration(item) for item in declarations] == expected
        assert body["generationConfig"]["thinkingConfig"]["thinking_budget"] == 1024
        return
    assert body["tools"] == adapter.provider.session.tools
    assert body["messages"][0]["role"] in ("system", "user")
    if adapter.name == "openai":
        assert body["reasoning_effort"] == "medium"
        assert body["max_completion_tokens"] == 4096
    else:
        assert body["thinking"]["budget_tokens"] == 1024
        assert body["max_tokens"] == 4096


def _sdk_declaration(item):
    # 3.6.1 的官方 FunctionDeclaration 序列化保留 snake_case JSON Schema 键。
    result = item.copy()
    result["parametersJsonSchema"] = result.pop("parameters_json_schema")
    result["responseJsonSchema"] = result.pop("response_json_schema")
    return result


def _assert_history(adapter, body):
    if adapter.name == "openai":
        assert body["messages"][-2]["tool_call_id"] == "one"
        assert body["messages"][-1]["tool_call_id"] == "two"
        assert body["messages"][-3]["tool_calls"][0]["function"]["arguments"] == "{}"
    elif adapter.name == "anthropic":
        assistant = body["messages"][-2]
        assert assistant["content"][0]["signature"] == "opaque-synthetic-signature"
        results = body["messages"][-1]["content"]
        assert [block["tool_use_id"] for block in results] == ["one", "two"]
    else:
        assert (
            body["contents"][-2]["parts"][0]["thoughtSignature"]
            == "c3ludGhldGljLXNpZ25hdHVyZQ=="
        )
        results = body["contents"][-1]["parts"]
        assert [part["functionResponse"]["id"] for part in results] == ["one", "two"]


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (429, ProviderFailure.RATE_LIMIT),
        (500, ProviderFailure.SERVER),
        (503, ProviderFailure.SERVER),
        (529, ProviderFailure.SERVER),
        (401, None),
        (403, None),
        (400, None),
        (408, None),
    ],
)
async def test_platform_mapping_has_exactly_one_http_attempt(adapter, status, expected):
    adapter.script.append(
        (
            status,
            {"error": {"type": "overloaded_error", "message": KEY, "code": status}},
        )
    )
    if status == 529 and adapter.name == "anthropic":
        expected = ProviderFailure.OVERLOADED
    error_type = SDKError
    if expected is not None:
        error_type = RetryableProviderError
    with pytest.raises(error_type) as caught:
        await adapter.provider.complete(adapter.request())
    assert len(adapter.requests) == 1
    assert KEY not in repr(caught.value)
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None
    if expected is not None:
        assert caught.value.kind == expected


async def test_network_error_and_cancel_propagate_without_hidden_retry(adapter):
    adapter.script.append(httpx2.ConnectError(KEY))
    with pytest.raises(RetryableProviderError) as caught:
        await adapter.provider.complete(adapter.request())
    assert caught.value.kind == ProviderFailure.NETWORK
    assert caught.value.__context__ is None
    assert KEY not in str(caught.value)
    adapter.script.append(asyncio.CancelledError())
    with pytest.raises(asyncio.CancelledError):
        await adapter.provider.complete(adapter.request())
    assert len(adapter.requests) == 2


@pytest.mark.parametrize(
    "problem",
    [
        "unknown",
        "duplicate",
        "empty-id",
        "non-object",
        "truncated",
        "refused",
        "missing-usage",
        "missing-cache",
        "unsupported-cost",
        "secret",
    ],
)
async def test_bad_response_is_audited_and_stops_before_tools(adapter, problem):
    document = reply(adapter.name, [invocation()], text="正常")
    _corrupt(adapter.name, document, problem)
    adapter.script.append((200, document))
    response = await adapter.provider.complete(adapter.request())
    assert response.usage is None
    assert response.calls == ()
    assert response.raw
    assert KEY not in json.dumps(response.raw)
    assert "正常" in json.dumps(response.raw, ensure_ascii=False) or problem == "secret"
    with pytest.raises(SDKError):
        await adapter.provider.complete(adapter.request())
    assert len(adapter.requests) == 1


def _corrupt(name, document, problem):
    if name == "openai":
        _corrupt_openai(document, problem)
    elif name == "anthropic":
        _corrupt_anthropic(document, problem)
    else:
        _corrupt_gemini(document, problem)


def _corrupt_openai(document, problem):
    choice = document["choices"][0]
    call = choice["message"]["tool_calls"][0]
    if problem == "unknown":
        call["function"]["name"] = "unknown"
    elif problem == "duplicate":
        choice["message"]["tool_calls"].append(call.copy())
    elif problem == "empty-id":
        call["id"] = ""
    elif problem == "non-object":
        call["function"]["arguments"] = "[]"
    elif problem == "truncated":
        choice["finish_reason"] = "length"
    elif problem == "refused":
        choice["message"]["refusal"] = "refused"
    else:
        _corrupt_openai_usage(document, problem)


def _corrupt_openai_usage(document, problem):
    if problem == "missing-usage":
        del document["usage"]
    elif problem == "missing-cache":
        del document["usage"]["prompt_tokens_details"]["cached_tokens"]
    elif problem == "unsupported-cost":
        document["usage"]["prompt_tokens_details"]["cache_write_tokens"] = 4
    elif problem == "secret":
        document["choices"][0]["message"]["content"] = KEY


def _corrupt_anthropic(document, problem):
    call = document["content"][-1]
    if problem == "unknown":
        call["name"] = "unknown"
    elif problem == "duplicate":
        document["content"].append(call.copy())
    elif problem == "empty-id":
        call["id"] = ""
    elif problem == "non-object":
        call["input"] = []
    elif problem == "truncated":
        document["stop_reason"] = "max_tokens"
    elif problem == "refused":
        document["stop_reason"] = "refusal"
    else:
        _corrupt_anthropic_usage(document, problem)


def _corrupt_anthropic_usage(document, problem):
    if problem == "missing-usage":
        del document["usage"]
    elif problem == "missing-cache":
        del document["usage"]["cache_read_input_tokens"]
    elif problem == "unsupported-cost":
        document["usage"]["cache_creation_input_tokens"] = 4
    elif problem == "secret":
        document["content"][1]["text"] = KEY


def _corrupt_gemini(document, problem):
    candidate = document["candidates"][0]
    call = candidate["content"]["parts"][-1]["functionCall"]
    if problem == "unknown":
        call["name"] = "unknown"
    elif problem == "duplicate":
        candidate["content"]["parts"].append({"functionCall": call.copy()})
    elif problem == "empty-id":
        call["id"] = ""
    elif problem == "non-object":
        call["args"] = []
    elif problem == "truncated":
        candidate["finishReason"] = "CONTINUATION"
        candidate["continuationToken"] = "YQ=="
    elif problem == "refused":
        candidate["finishReason"] = "SAFETY"
    else:
        _corrupt_gemini_usage(document, problem)


def _corrupt_gemini_usage(document, problem):
    if problem == "missing-usage":
        del document["usageMetadata"]
    elif problem == "missing-cache":
        del document["usageMetadata"]["cachedContentTokenCount"]
    elif problem == "unsupported-cost":
        document["usageMetadata"]["toolUsePromptTokenCount"] = 4
    elif problem == "secret":
        document["candidates"][0]["content"]["parts"][0]["text"] = KEY


@pytest.mark.parametrize("field", ["model", "params", "key", "cap", "price", "calls"])
async def test_live_factory_rejects_missing_config_with_zero_requests(
    adapter, field, monkeypatch
):
    config = adapter.config
    if field == "model":
        config = replace(config, identity=replace(config.identity, model_id=" "))
    elif field == "params":
        config = replace(config, params={})
    elif field == "key":
        config = replace(config, api_key_env="PKDDZ_TEST_T21_MISSING")
        monkeypatch.delenv("PKDDZ_TEST_T21_MISSING", raising=False)
    elif field == "cap":
        config = replace(config, cost_cap_usd=None)
    elif field == "price":
        config = replace(config, price=None)
    else:
        config = replace(config, call_budget=0)
    with pytest.raises(ValueError):
        adapter.factory(config)
    assert adapter.requests == []


async def test_unknown_tool_result_or_cross_game_is_rejected_before_network(adapter):
    request = adapter.request(
        messages=(
            {
                "role": "tool",
                "tool_call_id": "unknown",
                "name": "get_rules",
                "result": {},
            },
        )
    )
    with pytest.raises((SDKError, ValueError)):
        await adapter.provider.complete(request)
    request = adapter.request(
        messages=({"role": "user", "observation": {"game_id": "other", "my_seat": 0}},)
    )
    with pytest.raises(SDKError):
        await adapter.provider.complete(request)
    assert adapter.requests == []


async def test_close_and_borrowed_client_ownership(adapter):
    await adapter.close()
    assert adapter.http.client.is_closed
    with pytest.raises(SDKError):
        await adapter.provider.complete(adapter.request())
    transport = TrackedTransport(adapter.handle)
    binding = SDKHTTP.from_transport(transport, owned=False)
    borrowed = adapter.provider_class(adapter.config, binding)
    await borrowed.aclose()
    assert binding.client.is_closed
    assert not transport.is_closed
    await transport.aclose()
