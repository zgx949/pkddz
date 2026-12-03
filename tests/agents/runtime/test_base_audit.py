"""T20 费用精度、缺价安全边界和 SQLite 持久脱敏验证。"""

from dataclasses import replace
from decimal import Decimal

import pytest
from tests.agents.runtime.base_fixtures import PRICE, Harness, response, submit

from pkddz.agents.audit.agent_cost import (
    PricingError,
    TokenPrice,
    Usage,
    add_cost,
    load_prices,
    require_price,
)
from pkddz.agents.runtime.agent_types import ProviderFailure, RetryableProviderError
from pkddz.agents.runtime.base import BaseAgent, TurnOutcome
from pkddz.store import open_database, read_llm_calls


def test_exact_cost_uses_cached_subset_once():
    assert PRICE.cost(Usage(100, 20, 10)) == Decimal("0.000345")
    prices = {"synthetic": PRICE}
    assert require_price(prices, "synthetic") is PRICE
    with pytest.raises(PricingError, match="价格"):
        require_price(prices, "unknown-model")


@pytest.mark.parametrize("values", [(-1, 0, 0), (1, True, 0), (1, 0, 2), (1.5, 0, 0)])
def test_invalid_usage_rejected(values):
    with pytest.raises(PricingError):
        Usage(*values)


@pytest.mark.parametrize(
    "value", [Decimal("NaN"), Decimal("Infinity"), Decimal("-1"), 1.0]
)
def test_invalid_prices_rejected(value):
    with pytest.raises(PricingError):
        TokenPrice(value, Decimal("1"), Decimal("1"))


async def test_missing_price_rejected_before_provider_or_logs(tmp_path):
    harness = Harness(tmp_path / "no-price.db", [])
    with pytest.raises(ValueError, match="价格"):
        replace(harness.agent.audit.config, price=None)
    assert harness.provider.requests == []
    assert read_llm_calls(harness.connection, "game") == []


async def test_full_call_log_is_persistent_redacted_and_recomputable(tmp_path):
    marker = "SYNTHETIC-CREDENTIAL-ONLY"
    path = tmp_path / "audit.db"
    harness = _audited_harness(path, marker)
    assert await harness.run() == TurnOutcome.ACCEPTED
    harness.connection.close()
    reopened = open_database(path)
    call = read_llm_calls(reopened, "game")[0]
    assert (call.turn_id, call.seat, call.agent_id) == (1, 0, "agent0")
    assert call.latency_ms == 321
    assert call.ts == "2026-11-28T00:00:00Z"
    assert call.request["model_id"] == "test-model"
    assert call.request["params"]["temperature"] == 0.25
    assert call.request["tools"][0]["name"] == "submit_action"
    assert call.response["usage"] == {
        "input_tokens": 100,
        "output_tokens": 20,
        "cached_input_tokens": 10,
    }
    assert call.response["tool_calls"][0]["arguments"]["taunt"] == "本人的演出"
    exact = call.response["accounting"]["exact_cost_usd"]
    assert Decimal(exact) == PRICE.cost(Usage(100, 20, 10))
    assert call.cost_usd == float(Decimal(exact))
    assert harness.agent.audit.known_cost_usd == Decimal(exact)
    assert harness.agent.audit.cost_complete
    _check_redaction(call, harness, marker)
    reopened.close()


def _audited_harness(path, marker):
    text = f"safe response Bearer fake-bearer {marker}"
    output = response(
        submit(taunt="本人的演出", reason="公开理由"),
        text=text,
        raw={"metadata": {"api_key": "SYNTHETIC-NESTED-SECRET"}},
    )
    harness = Harness(path, [(321, output)], secrets=(marker,))
    settings = replace(
        harness.settings,
        params={
            "temperature": 0.25,
            "reasoning_effort": "synthetic",
            "api_key": "SYNTHETIC-PARAM-SECRET",
            "nested": [marker],
        },
        tools=(
            {
                "name": "submit_action",
                "parameters": {
                    "properties": {
                        "reason": {"type": "string"},
                        "taunt": {"type": "string"},
                        "emotion": {"type": "string"},
                    }
                },
            },
        ),
    )
    harness.agent = BaseAgent(
        harness.provider, harness.boundary, harness.agent.audit.config, settings
    )
    return harness


def _check_redaction(call, harness, marker):
    serialized = str(call.model_dump()) + str(harness.provider.requests)
    assert marker not in serialized
    assert "SYNTHETIC-NESTED-SECRET" not in serialized
    assert "SYNTHETIC-PARAM-SECRET" not in serialized
    assert "fake-bearer" not in serialized
    assert "[REDACTED]" in serialized
    assert "reason" in call.request["tools"][0]["parameters"]["properties"]
    assert "taunt" in harness.provider.requests[0].tools[0]["parameters"]["properties"]


def test_yaml_prices_preserve_exact_decimal_and_synthetic_config_only(tmp_path):
    path = tmp_path / "pricing.yaml"
    path.write_text(
        "synthetic-model:\n  input: 0.12345678901234567890123456789\n"
        "  output: 2\n  cached_input: 0.00001\n",
        encoding="utf-8",
    )
    price = require_price(load_prices(path), "synthetic-model")
    assert price.input == Decimal("0.12345678901234567890123456789")
    assert price.cost(Usage(1, 0)) == Decimal("0.00000012345678901234567890123456789")
    assert add_cost(Decimal("1E100"), Decimal("1E-100")) != Decimal("1E100")


@pytest.mark.parametrize(
    "source",
    [
        "",
        "[]",
        "model: {}",
        "model: {input: -1, output: 1, cached_input: 1}",
        "model: {input: NaN, output: 1, cached_input: 1}",
        "model: {input: bad, output: 1, cached_input: 1}",
        "model: {}\nmodel: {}",
        "model: {input: 1, input: 2, output: 1, cached_input: 1}",
        "model: {input: 1, output: 1, cached_input: 1, unknown: 0}",
        "model: !!python/object:fake {}",
    ],
)
def test_invalid_price_config_fails_closed(tmp_path, source):
    path = tmp_path / "invalid.yaml"
    path.write_text(source, encoding="utf-8")
    with pytest.raises(PricingError):
        load_prices(path)


async def test_failure_usage_is_costed_and_missing_usage_marked_incomplete(tmp_path):
    known = RetryableProviderError(
        ProviderFailure.SERVER, "known cost", usage=Usage(50, 2, 5)
    )
    unknown = RetryableProviderError(ProviderFailure.RATE_LIMIT, "unknown usage")
    harness = Harness(
        tmp_path / "failure-cost.db",
        [
            (100, known),
            (100, unknown),
            (10, response(submit())),
        ],
    )
    assert await harness.run() == TurnOutcome.ACCEPTED
    calls = read_llm_calls(harness.connection, "game")
    assert calls[0].cost_usd == float(PRICE.cost(Usage(50, 2, 5)))
    assert calls[1].response["accounting"]["complete"] is False
    assert calls[1].response["accounting"]["exact_cost_usd"] is None
    assert "UNACCOUNTED_USAGE" in calls[1].error
    assert harness.agent.audit.known_cost_usd == (
        PRICE.cost(Usage(50, 2, 5)) + PRICE.cost(Usage(100, 20, 10))
    )
    assert harness.agent.audit.cost_complete is False


async def test_success_without_usage_suspends_before_tool_execution(tmp_path):
    harness = Harness(
        tmp_path / "missing-usage.db", [(10, response(submit(), usage=None))]
    )
    with pytest.raises(PricingError, match="费用不完整"):
        await harness.run()
    assert harness.boundary.calls == []
    call = read_llm_calls(harness.connection, "game")[0]
    assert call.response["usage"] is None
    assert call.response["accounting"]["complete"] is False
    assert "UNACCOUNTED_USAGE" in call.error
    assert harness.agent.audit.cost_complete is False
    with pytest.raises(PricingError, match="费用不完整"):
        await harness.agent.resume()


async def test_private_hands_and_presentation_do_not_enter_retry_context(tmp_path):
    error = RetryableProviderError(ProviderFailure.OVERLOADED, "synthetic")
    harness = Harness(
        tmp_path / "privacy.db",
        [
            (5, response(submit("PASS", taunt="OWN-TAUNT", reason="OWN-REASON"))),
            (15, error),
            (10, response(submit())),
        ],
    )
    assert await harness.run() == TurnOutcome.ACCEPTED
    retried = str(harness.provider.requests[1:])
    assert "OWN-TAUNT" not in retried
    assert "OWN-REASON" not in retried
    assert "88889999TTTTJJJJQ" not in retried
    assert "QQQKKKKAAAA2222XD" not in retried
    assert "card_ids" not in retried
    assert "seat_map" not in retried
    assert (
        harness.provider.requests[1].messages == harness.provider.requests[2].messages
    )


async def test_unknown_exception_secret_is_redacted_in_sqlite(tmp_path):
    marker = "SYNTHETIC-ERROR-SECRET"
    harness = Harness(
        tmp_path / "error-secret.db",
        [
            (5, ValueError(f"synthetic failure {marker}")),
        ],
        secrets=(marker,),
    )
    with pytest.raises(ValueError):
        await harness.run()
    call = read_llm_calls(harness.connection, "game")[0]
    assert marker not in str(call.model_dump())
    assert "[REDACTED]" in call.error
