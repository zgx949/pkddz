"""真实 T20 排队与默认提交绑定的兼容检查。"""

import pytest

from pkddz.agents.runtime.agent_calls import ModelSettings
from pkddz.agents.runtime.agent_execution import queue_tool
from pkddz.agents.runtime.agent_submission import BID_SUBMISSION, SubmissionBinding
from pkddz.agents.runtime.agent_types import ToolInvocation
from pkddz.engine import CallKind


def test_default_binding_and_bid_submit_classification():
    settings = ModelSettings({}, (), ())
    assert settings.submission_binding == SubmissionBinding("submit_action", "turn_id")
    old = queue_tool(ToolInvocation("one", "submit_action", {}), 7, lambda: "id")
    bid = queue_tool(
        ToolInvocation("two", "submit_bid", {}),
        8,
        lambda: "bid",
        submission_binding=BID_SUBMISSION,
    )
    assert old.kind is bid.kind is CallKind.SUBMIT
    assert old.call.arguments == {"turn_id": 7, "request_id": "id"}
    assert bid.call.arguments == {"decision_id": 8, "request_id": "bid"}


def test_explicit_invalid_identity_is_not_silently_overwritten():
    raw = {"decision_id": 1, "request_id": "old", "action": "no_call"}
    queued = queue_tool(
        ToolInvocation("id", "submit_bid", raw),
        8,
        lambda: "new",
        submission_binding=BID_SUBMISSION,
    )
    assert queued.call.arguments == raw
    assert raw == {"decision_id": 1, "request_id": "old", "action": "no_call"}
    assert (
        queue_tool(
            ToolInvocation("id", "submit_action", {}),
            8,
            lambda: "q",
            submission_binding=BID_SUBMISSION,
        ).kind
        is CallKind.QUERY
    )
    with pytest.raises(ValueError):
        SubmissionBinding("free", "no_budget")
