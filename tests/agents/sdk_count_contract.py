"""T21 N1：官方 SDK 原始计数贯通真实预算/工具/SQLite，不相加输出分项。"""

from decimal import Decimal

import pytest
from sdk_fixtures import KEY, invocation, reply
from sdk_integration import timestamp
from test_tools_boundary import Bridge
from tool_support import Table

from pkddz.agents import (
    AuditConfig,
    BaseAgent,
    DriverPolicy,
    ModelSettings,
    PricingError,
    RetryPolicy,
    TokenPrice,
    TurnOutcome,
    Usage,
)
from pkddz.agents.prompts import PromptContext, load_prompts
from pkddz.core import RulesConfig
from pkddz.engine import Seat
from pkddz.store import read_llm_calls

OUTPUT_FIELDS = (
    "reasoning_tokens",
    "accepted_prediction_tokens",
    "rejected_prediction_tokens",
    "text_tokens",
)
PROBLEMS = ("zero", "total", "above", "missing", "null", "bool", "string", "negative")
PRICE = TokenPrice(Decimal("1.125"), Decimal("7.25"), Decimal("0.375"))
EXACT = Decimal("0.000381125")


def document(details):
    result = reply(
        "openai",
        [invocation("submit", "submit_action", {"cards": "3", "request_id": "count"})],
    )
    result["usage"] = {
        "prompt_tokens": 113,
        "completion_tokens": 37,
        "total_tokens": 150,
        "prompt_tokens_details": {"cached_tokens": 19},
        "completion_tokens_details": details,
    }
    return result


def detail_case(field, problem, total):
    values = {
        "zero": 0,
        "total": total,
        "above": total + 1,
        "null": None,
        "bool": False,
        "string": str(total),
        "negative": -1,
    }
    if problem == "missing":
        return {}
    return {field: values[problem]}


async def check_output(adapter, field, problem, tmp_path):
    details = detail_case(field, problem, 37)
    await check_round(adapter, document(details), problem, tmp_path)


async def check_prompt(adapter, field, problem, tmp_path):
    response = document({"reasoning_tokens": 11})
    details = {"cached_tokens": 19, **detail_case(field, problem, 113)}
    if field == "cached_tokens":
        details = detail_case(field, problem, 113)
        if problem == "missing":
            problem = "missing-cached"
    response["usage"]["prompt_tokens_details"] = details
    await check_round(adapter, response, problem, tmp_path)


async def make_agent(adapter, table):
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
    return (
        BaseAgent(adapter.provider, bridge.boundary, audit, settings),
        bridge,
        observation,
    )


async def check_round(adapter, response, problem, tmp_path):
    table = Table(tmp_path / "inclusive-count.db", secrets=(KEY,))
    try:
        agent, bridge, observation = await make_agent(adapter, table)
        start = len(table.engine.state.events)
        budget = bridge.runtime.budget
        assert budget is table.tools.turn_budget()
        adapter.script.append((200, response))
        policy = DriverPolicy(RetryPolicy(), bridge.wait)
        known = problem in ("zero", "total", "missing", "nullable", "overlap")
        if known:
            assert (
                await agent.run_turn(bridge.runtime, observation, policy)
                == TurnOutcome.ACCEPTED
            )
        else:
            with pytest.raises(PricingError):
                await agent.run_turn(bridge.runtime, observation, policy)
            assert budget.snapshot().submits_left == 2
            assert not any(
                event.type == "ToolCalled"
                for event in table.engine.state.events[start:]
            )
        rows = read_llm_calls(table.connection, "game")
        assert len(rows) == len(adapter.requests) == 1
        raw = rows[0].response["raw"]
        if not known:
            raw = raw["sdk_response"]
        assert raw["_http_response"]["usage"] == response["usage"]
        assert agent.audit.cost_complete == known
        assert rows[0].response["accounting"]["complete"] == known
        assert sum(
            event.type == "ActionPlayed" for event in table.engine.state.events
        ) == int(known)
        assert not any(
            event.type == "GameForfeited" for event in table.engine.state.events
        )
        check_cost(rows[0], known, response["usage"].get("prompt_tokens_details"))
    finally:
        table.close()


def check_cost(row, known, prompt):
    if known:
        cached = prompt["cached_tokens"]
        exact = {
            0: Decimal("0.000395375"),
            19: EXACT,
            113: Decimal("0.000310625"),
        }[cached]
        assert PRICE.cost(Usage(113, 37, cached)) == exact
        assert row.response["accounting"]["exact_cost_usd"] == str(exact)
        if cached == 19:
            assert exact == EXACT
    else:
        assert row.response["accounting"]["exact_cost_usd"] is None
        assert row.response["usage"] is None and row.response["tool_calls"] == []
