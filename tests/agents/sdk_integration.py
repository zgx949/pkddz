"""官方 SDK 假 HTTP 贯通真实 T19/T20/T17、SQLite/GameEngine/T11 的回合。"""

import asyncio
import json
import logging

import httpx2
import pytest
from sdk_contract import _corrupt
from sdk_fixtures import KEY, PRICE, invocation, reply
from test_tools_boundary import Bridge
from tool_repair_support import raw_storage
from tool_support import Table

from pkddz.agents import (
    AuditConfig,
    BaseAgent,
    DriverPolicy,
    ModelSettings,
    RetryPolicy,
)
from pkddz.agents.agent_cost import PricingError
from pkddz.agents.base import TurnOutcome
from pkddz.agents.prompts import PromptContext, load_prompts
from pkddz.agents.sdk_json import SDKError
from pkddz.core import RulesConfig
from pkddz.engine import Seat, ToolCalled
from pkddz.store import read_llm_calls


def timestamp():
    return "2026-11-28T00:00:00Z"


async def game_agent(adapter, table):
    observation = await table.sessions[0].dispatch("get_observation", {})
    bridge = Bridge(table)
    rendered = load_prompts().render(
        observation,
        context=PromptContext(
            "game", 1, Seat.LANDLORD, RulesConfig(), bridge.runtime.budget.snapshot()
        ),
    )
    settings = ModelSettings(
        adapter.config.params,
        tuple(adapter.provider.session.tools),
        ({"role": "system", "content": rendered.system},),
    )
    audit = AuditConfig(
        table.connection, adapter.config.identity, PRICE, timestamp, secrets=(KEY,)
    )
    agent = BaseAgent(adapter.provider, bridge.boundary, audit, settings)
    return agent, bridge, observation


async def test_complete_turn_replays_known_failure_then_new_id_corrects(
    adapter, tmp_path
):
    table = Table(tmp_path / "native-sdk-game.db", secrets=(KEY,))
    try:
        agent, bridge, observation = await game_agent(adapter, table)
        _enqueue_correction(adapter)
        policy = DriverPolicy(RetryPolicy(), bridge.wait)
        assert (
            await agent.run_turn(bridge.runtime, observation, policy)
            == TurnOutcome.ACCEPTED
        )
        _assert_completed(adapter, table, agent, bridge)
    finally:
        table.close()


def _enqueue_correction(adapter):
    adapter.enqueue(
        [invocation("rules", "get_rules"), invocation("counter", "get_card_counter")],
        text="先看公开信息",
    )
    adapter.enqueue(
        [invocation("bad", "submit_action", {"request_id": "known-bad", "cards": None})]
    )
    adapter.enqueue(
        [
            invocation(
                "replay", "submit_action", {"request_id": "known-bad", "cards": "3"}
            )
        ]
    )
    adapter.enqueue(
        [
            invocation(
                "correct", "submit_action", {"request_id": "corrected", "cards": "3"}
            )
        ]
    )


def _assert_completed(adapter, table, agent, bridge):
    assert len(adapter.requests) == 4
    _assert_game(table, agent, bridge)
    calls = read_llm_calls(table.connection, "game")
    assert len(calls) == 4
    assert agent.audit.cost_complete
    assert calls[-1].request["model_id"] == adapter.config.identity.model_id
    assert calls[-1].request["params"] == adapter.config.params
    assert calls[-1].response["raw"]
    assert KEY not in repr(calls)
    _assert_private_context(adapter)


def _assert_game(table, agent, bridge):
    events = table.engine.state.events
    assert sum(event.type == "ActionPlayed" for event in events) == 1
    assert sum(event.type == "GameForfeited" for event in events) == 0
    input_failures = [
        event
        for event in events
        if isinstance(event, ToolCalled)
        and event.payload.tool == "submit_action"
        and not event.payload.ok
    ]
    assert len(input_failures) == 1
    assert bridge.runtime.budget.snapshot().submits_left == 0
    results = [
        message["result"] for message in agent.history if message["role"] == "tool"
    ]
    assert results[-3] == results[-2]
    assert results[-3]["error"] == "INVALID_TOOL_ARGUMENTS"
    assert results[-1]["ok"] is True


def _assert_private_context(adapter):
    bodies = [json.loads(request.content) for request in adapter.requests]
    text = json.dumps(bodies, ensure_ascii=False)
    assert "my_hand" in text
    assert '"hands"' not in text
    assert '"seed"' not in text and '"referee"' not in text
    assert "_adapter_call_id" not in text


@pytest.mark.parametrize(
    "problem", ["missing-usage", "refused", "non-object", "truncated"]
)
async def test_unknown_usage_suspends_without_tool_or_player_penalty(
    adapter, tmp_path, problem
):
    table = Table(tmp_path / "unknown-usage.db", secrets=(KEY,))
    try:
        agent, bridge, observation = await game_agent(adapter, table)
        document = reply(
            adapter.name,
            [
                invocation(
                    "submit", "submit_action", {"cards": "3", "request_id": "safe"}
                )
            ],
        )
        _corrupt(adapter.name, document, problem)
        adapter.script.append((200, document))
        before = bridge.runtime.budget.snapshot().submits_left
        with pytest.raises(PricingError):
            await agent.run_turn(
                bridge.runtime, observation, DriverPolicy(RetryPolicy(), bridge.wait)
            )
        assert bridge.runtime.budget.snapshot().submits_left == before
        assert not agent.audit.cost_complete
        assert len(adapter.requests) == 1
        assert (
            sum(event.type == "GameForfeited" for event in table.engine.state.events)
            == 0
        )
        calls = read_llm_calls(table.connection, "game")
        assert len(calls) == 1 and calls[0].response["raw"]
    finally:
        table.close()


async def test_t20_owns_platform_retry_and_audits_both_attempts(adapter, tmp_path):
    table = Table(tmp_path / "retry.db", secrets=(KEY,))
    try:
        agent, bridge, observation = await game_agent(adapter, table)
        adapter.script.append(
            (429, {"error": {"message": KEY, "type": "rate_limit_error", "code": 429}})
        )
        adapter.enqueue(
            [
                invocation(
                    "submit", "submit_action", {"cards": "3", "request_id": "safe"}
                )
            ]
        )
        result = await agent.run_turn(
            bridge.runtime,
            observation,
            DriverPolicy(RetryPolicy(max_attempts=2), bridge.wait),
        )
        assert result == TurnOutcome.ACCEPTED
        assert len(adapter.requests) == 2
        calls = read_llm_calls(table.connection, "game")
        assert len(calls) == 2
        assert calls[0].request["request_id"] == calls[1].request["request_id"]
        assert calls[0].request["attempt_id"] != calls[1].request["attempt_id"]
        assert not agent.audit.cost_complete
        assert KEY not in repr(calls)
        assert (
            sum(event.type == "TurnSuspended" for event in table.engine.state.events)
            == 1
        )
        assert (
            sum(event.type == "TurnResumed" for event in table.engine.state.events) == 1
        )
    finally:
        table.close()


async def test_cancel_inflight_http_propagates_and_can_close(adapter):
    entered = asyncio.Event()
    release = asyncio.Event()

    async def block(request):
        entered.set()
        await release.wait()
        return httpx2.Response(200, request=request)

    adapter.script.append(block)
    task = asyncio.create_task(adapter.provider.complete(adapter.request()))
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert task.done() and len(adapter.requests) == 1
    await adapter.close()
    assert adapter.http.client.is_closed


async def test_rule_failure_same_id_replays_before_new_id_correction(adapter, tmp_path):
    table = Table(tmp_path / "rule-correction.db", secrets=(KEY,))
    try:
        agent, bridge, observation = await game_agent(adapter, table)
        _enqueue_rule_correction(adapter)
        result = await agent.run_turn(
            bridge.runtime, observation, DriverPolicy(RetryPolicy(), bridge.wait)
        )
        assert result == TurnOutcome.ACCEPTED
        assert len(adapter.requests) == 3
        assert bridge.runtime.budget.snapshot().submits_left == 0
        events = table.engine.state.events
        assert sum(event.type == "ActionRejected" for event in events) == 1
        assert sum(event.type == "ActionPlayed" for event in events) == 1
        results = [
            message["result"] for message in agent.history if message["role"] == "tool"
        ]
        assert results[0]["reason_code"] == results[1]["reason_code"] == "MUST_PLAY"
        assert results[1]["duplicate"] is True
        assert results[-1]["ok"] is True
    finally:
        table.close()


def _enqueue_rule_correction(adapter):
    adapter.enqueue(
        [
            invocation(
                "illegal",
                "submit_action",
                {"cards": "PASS", "request_id": "rule-bad"},
            )
        ]
    )
    adapter.enqueue(
        [
            invocation(
                "same-id", "submit_action", {"cards": "3", "request_id": "rule-bad"}
            )
        ]
    )
    adapter.enqueue(
        [
            invocation(
                "new-id", "submit_action", {"cards": "3", "request_id": "rule-good"}
            )
        ]
    )


@pytest.mark.parametrize("signed_tail", [True, False])
async def test_gemini_pruned_signed_call_fails_closed_with_real_t20_history(
    adapter, tmp_path, *, signed_tail
):
    table = Table(tmp_path / "signed-tail.db", secrets=(KEY,))
    try:
        agent, bridge, observation = await game_agent(adapter, table)
        document = reply(
            "gemini",
            [
                invocation(
                    "accepted",
                    "submit_action",
                    {"cards": "3", "request_id": "accepted"},
                ),
                invocation("unexecuted", "get_rules"),
            ],
        )
        if signed_tail:
            document["candidates"][0]["content"]["parts"][-1]["thoughtSignature"] = (
                "dGFpbA=="
            )
        adapter.script.append((200, document))
        assert (
            await agent.run_turn(
                bridge.runtime, observation, DriverPolicy(RetryPolicy(), bridge.wait)
            )
            == TurnOutcome.ACCEPTED
        )
        history = agent.history
        assert len(history[-2]["tool_calls"]) == 1
        with pytest.raises(SDKError, match="无法忠实续聊"):
            await adapter.provider.complete(adapter.request(messages=history))
        assert len(adapter.requests) == 1
    finally:
        table.close()


async def test_echoed_credential_never_reaches_sql_wal_or_logs(
    adapter, tmp_path, caplog
):
    table = Table(tmp_path / "sdk-secret.db", secrets=(KEY,))
    try:
        agent, bridge, observation = await game_agent(adapter, table)
        caplog.set_level(logging.DEBUG)
        adapter.enqueue(
            [
                invocation(
                    "submit", "submit_action", {"cards": "3", "request_id": "safe"}
                )
            ],
            text=KEY,
        )
        with pytest.raises(PricingError):
            await agent.run_turn(
                bridge.runtime, observation, DriverPolicy(RetryPolicy(), bridge.wait)
            )
        assert KEY.encode() not in raw_storage(table)
        assert KEY not in caplog.text
        assert KEY not in repr(read_llm_calls(table.connection, "game"))
        assert bridge.runtime.budget.snapshot().submits_left == 2
    finally:
        table.close()
