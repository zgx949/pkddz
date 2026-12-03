"""竞叫声明直接消费真实 S1 参数，旧四种声明保持快照。"""

import pytest

from pkddz.agents.bidding.bid_models import EmptyBidArgs, SubmitBidArgs
from pkddz.agents.bidding.bid_schema import export_bid_openai_tools
from pkddz.engine.bidding import bid_state


def test_bid_schema_is_fixed_fresh_and_derived_from_real_submission():
    tools = export_bid_openai_tools()
    assert [x["function"]["name"] for x in tools] == [
        "get_bid_rules",
        "get_bid_observation",
        "submit_bid",
    ]
    assert SubmitBidArgs is bid_state.Submission
    assert tools[-1]["function"]["parameters"] == SubmitBidArgs.model_json_schema()
    assert tools[0]["function"]["parameters"]["additionalProperties"] is False
    tools[0]["function"]["name"] = "mutated"
    assert export_bid_openai_tools()[0]["function"]["name"] == "get_bid_rules"
    with pytest.raises(ValueError):
        EmptyBidArgs.model_validate({"seed": "forbidden"})
