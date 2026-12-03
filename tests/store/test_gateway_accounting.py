"""Only the explicit unpriced variant may retain tokens without a price table."""

from copy import deepcopy

import pytest

from pkddz.store import LlmCall, StoreError
from pkddz.store.audit import showmatch_audit


def unpriced_call():
    """Use a complete synthetic bid audit identity and normalized actual usage."""
    return LlmCall(
        game_id="game",
        turn_id=1,
        seat=2,
        agent_id="actor",
        input_tokens=20,
        output_tokens=2,
        cost_usd=0,
        latency_ms=1,
        ts="2026-11-30T00:00:00Z",
        error=None,
        request={
            "request_id": "r",
            "attempt_id": "a",
            "model_id": "gateway-model",
            "params": {},
            "messages": [],
            "tools": [],
        },
        response={
            "usage": {"input_tokens": 20, "output_tokens": 2, "cached_input_tokens": 3},
            "accounting": {
                "complete": False,
                "exact_cost_usd": None,
                "usd_per_million": None,
                "reason": "unpriced_gateway",
            },
        },
    )


def test_unpriced_preserves_strict_real_usage_and_unknown_price():
    call = unpriced_call()
    assert showmatch_audit.validate_audit_call(call) == call
    missing = call.model_copy(
        update={
            "input_tokens": 0,
            "output_tokens": 0,
            "response": {**call.response, "usage": None},
        }
    )
    assert showmatch_audit.validate_audit_call(missing) == missing


@pytest.mark.parametrize(
    "variant",
    [
        "priced",
        "exact",
        "price",
        "cost",
        "bool",
        "mismatch",
        "missing_usage",
        "reason",
        "missing_exact",
        "missing_price",
    ],
)
def test_malformed_unpriced_or_forged_price_witness_is_rejected(variant):
    call = unpriced_call()
    response = deepcopy(call.response)
    accounting = response["accounting"]
    updates = {}
    if variant == "priced":
        accounting["complete"] = True
    elif variant == "exact":
        accounting["exact_cost_usd"] = "0"
    elif variant == "price":
        accounting["usd_per_million"] = {
            "input": "0",
            "output": "0",
            "cached_input": "0",
        }
    elif variant == "cost":
        updates["cost_usd"] = 0.1
    elif variant in ("bool", "mismatch"):
        response["usage"]["input_tokens"] = {"bool": True, "mismatch": 21}[variant]
    elif variant == "missing_usage":
        response["usage"] = None
    elif variant in ("missing_exact", "missing_price"):
        accounting.pop(
            {"missing_exact": "exact_cost_usd", "missing_price": "usd_per_million"}[
                variant
            ]
        )
    else:
        accounting["reason"] = "unpriced_other"
    with pytest.raises(StoreError):
        showmatch_audit.validate_audit_call(
            call.model_copy(update={**updates, "response": response})
        )
