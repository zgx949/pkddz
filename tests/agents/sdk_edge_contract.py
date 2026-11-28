"""T21 原生签名、严格输入、实例隔离及费用完整性的追加离线边界。"""

from copy import deepcopy
from dataclasses import replace

import httpx2
import pytest
from sdk_fixtures import KEY, Adapter, continued, invocation, reply

from pkddz.agents.sdk_json import SDKError, arguments


@pytest.mark.parametrize(
    "value",
    [
        '{"x":1,"x":2}',
        '{"x":NaN}',
        '{"x":Infinity}',
        '{"x":1e999}',
        "[1]",
        "null",
        '{"x":',
        '"{}"',
    ],
)
async def test_strict_json_arguments_never_become_empty_calls(adapter, value):
    with pytest.raises(ValueError):
        arguments(value)
    if adapter.name != "openai":
        return
    document = reply("openai", [invocation()], text="bad arguments")
    document["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"] = value
    adapter.script.append((200, document))
    response = await adapter.provider.complete(adapter.request())
    assert response.calls == () and response.usage is None
    assert len(adapter.requests) == 1


async def test_optional_gemini_id_is_local_only_and_signature_is_preserved(adapter):
    calls = [invocation()]
    if adapter.name == "gemini":
        calls = [invocation(None), invocation(None, "get_card_counter")]
    adapter.enqueue(calls, text="查询")
    request = adapter.request()
    response = await adapter.provider.complete(request)
    assert response.usage is not None
    assert len({call.call_id for call in response.calls}) == len(calls)
    adapter.enqueue(text="结果已收到")
    await adapter.provider.complete(continued(request, response))
    if adapter.name == "gemini":
        assistant = adapter.body()["contents"][-2]["parts"]
        assert "id" not in assistant[-1]["functionCall"]
        results = adapter.body()["contents"][-1]["parts"]
        assert all("id" not in part["functionResponse"] for part in results)
        assert assistant[0]["thoughtSignature"] == "c3ludGhldGljLXNpZ25hdHVyZQ=="


async def test_same_round_missing_or_wrong_results_never_reach_http(adapter):
    adapter.enqueue([invocation("a"), invocation("b", "get_card_counter")])
    request = adapter.request()
    response = await adapter.provider.complete(request)
    next_request = continued(request, response)
    with pytest.raises(SDKError):
        await adapter.provider.complete(
            replace(next_request, messages=next_request.messages[:-1])
        )
    wrong = deepcopy(next_request.messages)
    wrong[-1]["name"] = "get_rules"
    with pytest.raises(SDKError):
        await adapter.provider.complete(replace(next_request, messages=wrong))
    assert len(adapter.requests) == 1


async def test_signed_native_history_cannot_be_forged_in_another_instance(
    adapter, monkeypatch
):
    other = Adapter(adapter.name, monkeypatch)
    try:
        assert other.provider.session.replies is not adapter.provider.session.replies
        adapter.enqueue([invocation()], text="one session only")
        request = adapter.request()
        response = await adapter.provider.complete(request)
        next_request = continued(request, response)
        if adapter.name == "openai":
            assert other.provider.session.replies == {}
            return
        with pytest.raises(SDKError):
            await other.provider.complete(next_request)
        changed = deepcopy(next_request.messages)
        changed[-2]["content"] = "changed signed response"
        with pytest.raises(SDKError):
            await adapter.provider.complete(replace(next_request, messages=changed))
        assert other.requests == []
    finally:
        await other.close()


@pytest.mark.parametrize("value", ['{"x":NaN}', '{"x":1,"x":2}', "not-json"])
async def test_bad_http_json_is_nonretryable_and_full_text_is_audited(adapter, value):
    async def malformed(request):
        return httpx2.Response(
            200,
            content=value,
            headers={"content-type": "application/json"},
            request=request,
        )

    adapter.script.append(malformed)
    response = await adapter.provider.complete(adapter.request())
    assert response.usage is None and response.calls == ()
    assert response.raw
    assert len(adapter.requests) == 1


async def test_configuration_is_copied_and_attempt_budget_is_finite(adapter):
    request = adapter.request()
    original = deepcopy(adapter.config.params)
    adapter.config.params.clear()
    assert adapter.provider.session.config.params == original
    adapter.provider.session.attempts = adapter.provider.session.config.call_budget
    with pytest.raises(SDKError):
        await adapter.provider.complete(request)
    assert adapter.requests == []


async def test_no_secret_or_referee_projection_is_sent(adapter):
    request = adapter.request(
        messages=(
            {
                "role": "user",
                "observation": {
                    "game_id": "game",
                    "my_seat": 0,
                    "hands": {"1": "hidden"},
                },
            },
        )
    )
    with pytest.raises(ValueError):
        await adapter.provider.complete(request)
    request = adapter.request(messages=({"role": "user", "content": KEY},))
    with pytest.raises(SDKError):
        await adapter.provider.complete(request)
    assert adapter.requests == []


@pytest.mark.parametrize("value", [True, "100", -1, 1.5, None])
async def test_raw_usage_cannot_be_coerced_by_sdk_models(adapter, value):
    document = reply(adapter.name, [invocation()], text="usage must be exact")
    if adapter.name == "openai":
        document["usage"]["prompt_tokens"] = value
    elif adapter.name == "anthropic":
        document["usage"]["input_tokens"] = value
    else:
        document["usageMetadata"]["promptTokenCount"] = value
    adapter.script.append((200, document))
    response = await adapter.provider.complete(adapter.request())
    assert response.usage is None and response.calls == ()
    assert len(adapter.requests) == 1


async def test_unpriced_service_dimension_marks_cost_incomplete(adapter):
    document = reply(adapter.name, [invocation()], text="unknown billing tier")
    if adapter.name == "openai":
        document["service_tier"] = "priority"
    elif adapter.name == "anthropic":
        document["usage"]["service_tier"] = "priority"
    else:
        document["usageMetadata"]["trafficType"] = "PROVISIONED_THROUGHPUT"
    adapter.script.append((200, document))
    response = await adapter.provider.complete(adapter.request())
    assert response.usage is None and response.calls == ()
