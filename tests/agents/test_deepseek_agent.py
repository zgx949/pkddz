"""DeepSeek 使用官方 OpenAI 客户端与全截获 HTTP 的离线契约。"""

import asyncio
import importlib
import json
from collections import deque
from copy import deepcopy
from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace

import httpx2
import pytest
import sdk_cancel_contract
import sdk_contract
import sdk_hook_cancel_contract
import sdk_integration
import sdk_local_error_contract
import sdk_observer_contract
import sdk_status_cancel_contract
import sdk_transport_contract
from sdk_fixtures import KEY, MODEL, PRICE, Adapter, continued, invocation, openai_reply
from sdk_integration import game_agent
from tool_support import Table

from pkddz.agents import (
    AgentIdentity,
    DriverPolicy,
    RetryPolicy,
    Usage,
    export_openai_tools,
)
from pkddz.agents.agent_cost import PricingError
from pkddz.agents.deepseek_agent import DeepSeekProvider, create_deepseek_provider
from pkddz.agents.sdk_config import SDKConfig
from pkddz.agents.sdk_http import SDKHTTP
from pkddz.agents.sdk_json import SDKError
from pkddz.engine import Seat
from pkddz.store import read_llm_calls

OPENAI_CLIENT = importlib.import_module("openai._client")
REDACTED_USAGE = {
    "completion_tokens": 34,
    "prompt_cache_hit_tokens": 0,
    "prompt_cache_miss_tokens": 3230,
    "prompt_tokens": 3230,
    "prompt_tokens_details": {"cached_tokens": 0},
    "total_tokens": 3264,
}


def document(calls=(), *, text="正常", usage=True):
    result = openai_reply(calls, text)
    if usage:
        result["usage"].pop("prompt_tokens_details")
        result["usage"].update(prompt_cache_hit_tokens=10, prompt_cache_miss_tokens=90)
    else:
        result.pop("usage")
    return result


class DeepSeekAdapter(Adapter):
    """复用现有 HTTP 脚本与真实回合测试，单独固定 DeepSeek 协议。"""

    def __init__(self, monkeypatch):
        """只写入专用合成凭证，官方客户端 ambient 环境视图为空。"""
        monkeypatch.setenv("PKDDZ_TEST_DEEPSEEK_KEY", KEY)
        monkeypatch.setattr(OPENAI_CLIENT, "os", SimpleNamespace(environ={}))
        self.name = "openai"
        self.provider_class = DeepSeekProvider
        self.factory = create_deepseek_provider
        self.config = SDKConfig(
            AgentIdentity("game", Seat.LANDLORD, "agent0", MODEL),
            {"max_output_tokens": 4096},
            "PKDDZ_TEST_DEEPSEEK_KEY",
            Decimal("1"),
            PRICE,
            30,
        )
        self.script = deque()
        self.requests = []
        self.provider_class.preflight(self.config)
        self.http = SDKHTTP.offline(self.config, httpx2.MockTransport(self.handle))
        self.provider = self.provider_class(self.config, self.http)

    def enqueue(self, calls=(), *, text="", usage=True):
        """保留实际官方 JSON 序列化，使用 DeepSeek 原始缓存计数。"""
        self.script.append((200, document(calls, text=text, usage=usage)))


@pytest.fixture
async def adapter(monkeypatch):
    instance = DeepSeekAdapter(monkeypatch)
    yield instance
    await instance.close()


async def test_native_request_response_and_multitool_continuation(adapter):
    adapter.enqueue([invocation("one"), invocation("two", "get_card_counter")])
    request = adapter.request()
    response = await adapter.provider.complete(request)
    assert response.usage == Usage(100, 20, 10)
    assert len(response.calls) == 2
    body = adapter.body()
    assert body["tool_choice"] == "required"
    assert body["tools"] == export_openai_tools()
    assert all(tool["function"]["strict"] is False for tool in body["tools"])
    assert body["max_tokens"] == 4096
    assert body["thinking"] == {"type": "disabled"}
    assert body["model"] == MODEL
    assert not {"reasoning_effort", "max_completion_tokens"} & body.keys()
    sent = adapter.requests[0]
    assert str(sent.url) == "https://api.deepseek.com/v1/chat/completions"
    assert sent.headers["authorization"] == f"Bearer {KEY}"
    assert adapter.provider.client.max_retries == 0
    adapter.enqueue(text="收到")
    second = await adapter.provider.complete(continued(request, response))
    assert second.text == "收到"
    assert [message["role"] for message in adapter.body()["messages"]][-3:] == [
        "assistant",
        "tool",
        "tool",
    ]
    assert adapter.provider.session.cost == Decimal("0.000690")


async def test_length_without_tools_stops_turn_without_retry(adapter, tmp_path):
    reply = document(text="synthetic offline truncation")
    reply["choices"][0]["finish_reason"] = "length"
    reply["usage"] = {
        "completion_tokens": 2048,
        "prompt_cache_hit_tokens": 13184,
        "prompt_cache_miss_tokens": 1013,
        "prompt_tokens": 14197,
        "prompt_tokens_details": {"cached_tokens": 13184},
        "total_tokens": 16245,
    }
    table = Table(tmp_path / "truncated-deepseek.db", secrets=(KEY,))
    try:
        agent, bridge, observation = await game_agent(adapter, table)
        start = len(table.engine.state.events)
        adapter.script.append((200, reply))
        with pytest.raises(PricingError):
            await agent.run_turn(
                bridge.runtime,
                observation,
                DriverPolicy(RetryPolicy(max_attempts=2), bridge.wait),
            )
        rows = read_llm_calls(table.connection, "game")
        assert len(rows) == len(adapter.requests) == 1
        assert rows[0].response["usage"] is None
        assert rows[0].response["tool_calls"] == []
        assert adapter.http.capture.response == reply
        assert adapter.body()["tool_choice"] == "required"
        assert adapter.provider.session.is_incomplete and not agent.audit.cost_complete
        assert [event.type for event in table.engine.state.events[start:]] == [
            "TurnSuspended"
        ]
        with pytest.raises(SDKError):
            await adapter.provider.complete(adapter.request())
        assert len(adapter.requests) == 1
    finally:
        table.close()


@pytest.mark.parametrize(
    "field",
    [
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "prompt_cache_hit_tokens",
        "prompt_cache_miss_tokens",
    ],
)
@pytest.mark.parametrize("value", [None, True, "1", -1, 1.5])
async def test_raw_usage_rejects_missing_or_coerced_counts(adapter, field, value):
    reply = document([invocation()])
    reply["usage"][field] = value
    adapter.script.append((200, reply))
    response = await adapter.provider.complete(adapter.request())
    assert response.usage is None and not response.calls
    with pytest.raises(SDKError):
        await adapter.provider.complete(adapter.request())
    assert len(adapter.requests) == 1


@pytest.mark.parametrize("problem", ["cache-sum", "total", "reasoning", "new-cost"])
async def test_usage_must_cover_all_priced_dimensions(adapter, problem):
    reply = document([invocation()])
    if problem == "cache-sum":
        reply["usage"]["prompt_cache_hit_tokens"] = 11
    elif problem == "total":
        reply["usage"]["total_tokens"] = 121
    elif problem == "reasoning":
        reply["usage"]["completion_tokens_details"]["reasoning_tokens"] = 21
    else:
        reply["usage"]["completion_tokens_details"]["audio_tokens"] = 1
    adapter.script.append((200, reply))
    response = await adapter.provider.complete(adapter.request())
    assert response.usage is None and response.calls == ()


async def test_redacted_real_usage_through_provider_sdk_and_http(adapter):
    reply = document([invocation()])
    reply["usage"] = deepcopy(REDACTED_USAGE)
    adapter.script.append((200, reply))
    response = await adapter.provider.complete(adapter.request())
    assert adapter.http.capture.response == reply
    assert response.raw["_http_response"]["usage"] == REDACTED_USAGE
    assert response.raw["usage"] == REDACTED_USAGE
    assert response.usage == Usage(3230, 34, 0)
    assert len(response.calls) == 1 and response.calls[0].name == "get_rules"
    assert len(adapter.requests) == 1
    assert not adapter.provider.session.is_incomplete


@pytest.mark.parametrize("details", ["omitted", None, {}, {"cached_tokens": 10}])
async def test_optional_prompt_details_and_positive_cache_hit(adapter, details):
    reply = document([invocation()])
    if details != "omitted":
        reply["usage"]["prompt_tokens_details"] = details
    adapter.script.append((200, reply))
    response = await adapter.provider.complete(adapter.request())
    assert adapter.http.capture.response == reply
    assert response.usage == Usage(100, 20, 10)
    assert len(response.calls) == 1
    assert not adapter.provider.session.is_incomplete


@pytest.mark.parametrize(
    ("details", "hit"),
    [
        ({"cached_tokens": False}, 0),
        ({"cached_tokens": True}, 1),
        ({"cached_tokens": None}, 0),
        ({"cached_tokens": -1}, 0),
        ({"cached_tokens": "0"}, 0),
        ({"cached_tokens": 0.0}, 0),
        ({"cached_tokens": 1}, 0),
        ({"cached_tokens": 0, "audio_tokens": 0}, 0),
        (True, 0),
        ([], 0),
        ("0", 0),
    ],
)
async def test_prompt_details_fail_closed_before_tools(adapter, details, hit):
    reply = document([invocation()])
    reply["usage"] = deepcopy(REDACTED_USAGE)
    reply["usage"]["prompt_tokens_details"] = details
    reply["usage"]["prompt_cache_hit_tokens"] = hit
    reply["usage"]["prompt_cache_miss_tokens"] -= hit
    adapter.script.append((200, reply))
    response = await adapter.provider.complete(adapter.request())
    assert adapter.http.capture.response == reply
    assert response.usage is None and response.calls == ()
    assert response.raw["invalid_response"] is True
    assert adapter.provider.session.is_incomplete
    with pytest.raises(SDKError):
        await adapter.provider.complete(adapter.request())
    assert len(adapter.requests) == 1


@pytest.mark.parametrize("field", ["unknown_cost", "prompt_cache_miss_tokens"])
async def test_prompt_details_keep_top_level_and_cache_sum_checks(adapter, field):
    reply = document([invocation()])
    reply["usage"] = deepcopy(REDACTED_USAGE)
    reply["usage"][field] = 1
    adapter.script.append((200, reply))
    response = await adapter.provider.complete(adapter.request())
    assert response.usage is None and response.calls == ()
    assert adapter.provider.session.is_incomplete
    assert len(adapter.requests) == 1


@pytest.mark.parametrize("incomplete", [False, True])
async def test_pending_results_never_reach_network(adapter, *, incomplete):
    adapter.enqueue([invocation("one"), invocation("two", "get_card_counter")])
    request = adapter.request()
    response = await adapter.provider.complete(request)
    followup = continued(request, response)
    messages = list(followup.messages)
    if incomplete:
        messages.pop()
    else:
        messages[-1]["tool_call_id"] = "one"
    with pytest.raises(SDKError):
        await adapter.provider.complete(replace(followup, messages=tuple(messages)))
    assert len(adapter.requests) == 1


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"max_output_tokens": True},
        {"max_output_tokens": 100, "reasoning_effort": "none"},
    ],
)
def test_preflight_requires_only_explicit_output_limit(adapter, params):
    with pytest.raises(ValueError):
        DeepSeekProvider.preflight(replace(adapter.config, params=params))
    assert adapter.requests == []


async def test_redirect_response_cannot_forward_credentials(adapter):
    async def redirect(request):
        return httpx2.Response(
            307,
            headers={"location": "https://outside.invalid/collect"},
            request=request,
        )

    adapter.script.append(redirect)
    with pytest.raises(SDKError):
        await adapter.provider.complete(adapter.request())
    assert len(adapter.requests) == 1


async def test_request_and_response_secrets_do_not_reach_tools(adapter):
    request = adapter.request()
    messages = deepcopy(request.messages)
    messages[0]["content"] = KEY
    with pytest.raises(SDKError):
        await adapter.provider.complete(replace(request, messages=messages))
    assert adapter.requests == []
    adapter.enqueue([invocation()], text=KEY)
    response = await adapter.provider.complete(request)
    assert response.usage is None and not response.calls
    assert KEY not in json.dumps(response.raw)


async def test_cancellation_allows_owned_http_close(adapter):
    entered = asyncio.Event()

    async def block(_request):
        entered.set()
        await asyncio.Event().wait()

    adapter.script.append(block)
    task = asyncio.create_task(adapter.provider.complete(adapter.request()))
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await adapter.close()
    assert adapter.http.client.is_closed and not adapter.http.guard.pending


test_errors_once = sdk_contract.test_platform_mapping_has_exactly_one_http_attempt
test_network_cancel = (
    sdk_contract.test_network_error_and_cancel_propagate_without_hidden_retry
)
test_wrong_results = (
    sdk_contract.test_unknown_tool_result_or_cross_game_is_rejected_before_network
)
test_http_ownership = sdk_contract.test_close_and_borrowed_client_ownership
test_native_turn = (
    sdk_integration.test_complete_turn_replays_known_failure_then_new_id_corrects
)
test_rule_repair = (
    sdk_integration.test_rule_failure_same_id_replays_before_new_id_correction
)
test_sql_secret = sdk_integration.test_echoed_credential_never_reaches_sql_wal_or_logs
test_transport_attack = sdk_transport_contract.check_attack
test_transport_observer = sdk_transport_contract.check_observer
test_owned_close = sdk_transport_contract.check_owned_close
test_borrowed_close = sdk_transport_contract.check_borrowed_rebind
test_snapshot_once = sdk_transport_contract.check_snapshot_one_use
test_late_hook_cancel = sdk_transport_contract.check_cancelled_late_hook
test_transport_before_tools = sdk_transport_contract.check_real_round
test_local_round = sdk_local_error_contract.check_local_round
test_network_round = sdk_local_error_contract.check_network_round
test_inner_local = sdk_local_error_contract.check_inner_local_error
test_read_cancel = sdk_local_error_contract.check_read_cancel
test_response_hook = sdk_local_error_contract.check_response_hook_error
test_cancel_round = sdk_cancel_contract.check_cancel_round
test_pending_cancel = sdk_cancel_contract.check_pending_cancel_before_entry
test_hook_cancel = sdk_hook_cancel_contract.check_hook_cancel_round
test_status_cancel = sdk_status_cancel_contract.check_status_cancel_round


@pytest.mark.parametrize("case", sdk_observer_contract.NORMAL_CASES)
async def test_stream_observer(adapter, case, monkeypatch):
    monkeypatch.setattr(sdk_observer_contract, "reply", deepseek_reply)
    await sdk_observer_contract.check_normal(adapter, case)


def deepseek_reply(_name, calls, *, text="", usage=True):
    return document(calls, text=text, usage=usage)
