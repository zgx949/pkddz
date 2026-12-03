"""Director token restoration requires canonical unpriced accounting evidence."""

from copy import deepcopy

import pytest
from tests.store.test_gateway_accounting import unpriced_call

from pkddz.server.audit.agent_log_view import call_entry


@pytest.mark.parametrize(
    "usage",
    [
        {},
        None,
        {"input_tokens": True, "output_tokens": 2},
        {"input_tokens": 999, "output_tokens": 2},
        {"input_tokens": -20, "output_tokens": 2},
        {"input_tokens": 20, "output_tokens": 2.0},
        {"input_tokens": 20, "output_tokens": 2, "cached_input_tokens": True},
        {"input_tokens": 20, "output_tokens": 2, "cached_input_tokens": 21},
    ],
)
def test_unreliable_unpriced_usage_does_not_restore_sql_counts(usage):
    call = unpriced_call()
    call = call.model_copy(update={"response": {**call.response, "usage": usage}})
    entry = call_entry(call, 1, 1, "bid")
    assert entry["input_tokens"] is None and entry["output_tokens"] is None
    assert entry["cost_usd"] is None


@pytest.mark.parametrize("phase", ["bid", "play"])
@pytest.mark.parametrize("identifier", [None, 7])
def test_valid_canonical_usage_restores_real_counts_with_unknown_price(
    phase, identifier
):
    call = unpriced_call().model_copy(update={"id": identifier})
    entry = call_entry(call, 1, 1, phase)
    assert (entry["input_tokens"], entry["output_tokens"], entry["cost_usd"]) == (
        20,
        2,
        None,
    )


@pytest.mark.parametrize("field", ["complete", "exact_cost_usd", "usd_per_million"])
def test_forged_priced_marker_does_not_restore_unpriced_counts(field):
    call = unpriced_call()
    raw = deepcopy(call.response)
    raw["accounting"][field] = {
        "complete": True,
        "exact_cost_usd": "0",
        "usd_per_million": {},
    }[field]
    entry = call_entry(call.model_copy(update={"response": raw}), 1, 1, "bid")
    assert (entry["input_tokens"], entry["output_tokens"], entry["cost_usd"]) == (
        None,
        None,
        None,
    )


@pytest.mark.parametrize("complete", [True, False])
def test_legacy_priced_and_unknown_projection_is_unchanged(complete):
    call = unpriced_call()
    call = call.model_copy(
        update={"cost_usd": 0.5, "response": {"accounting": {"complete": complete}}}
    )
    entry = call_entry(call, 1, 1, "play")
    expected = (None, None, None)
    if complete:
        expected = (20, 2, 0.5)
    assert (
        entry["input_tokens"],
        entry["output_tokens"],
        entry["cost_usd"],
    ) == expected
