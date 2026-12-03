"""T20 F4/F6：批量入队前拒绝污染结构，仍完整审计已产生支出。"""

from dataclasses import replace
from uuid import uuid4

import pytest
from tests.agents.runtime.base_fixtures import PRICE, Harness, response, submit

from pkddz.agents.audit.agent_cost import Usage
from pkddz.agents.runtime.agent_execution import UnsafeToolInputError
from pkddz.agents.runtime.agent_types import ToolInvocation
from pkddz.engine import Budget
from pkddz.store import read_llm_calls


@pytest.mark.parametrize("location", ["call_id", "request_id", "argument", "tool_name"])
async def test_contaminated_batch_never_reaches_prepare_dispatch_or_wal(
    tmp_path, location
):
    marker = "private-" + uuid4().hex
    call = _contaminated_call(location, marker)
    safe_first = ToolInvocation("safe-first", "get_observation", {})
    harness = Harness(
        tmp_path / "unsafe-ids.db",
        [
            (5, response(safe_first, call)),
        ],
        secrets=(marker,),
    )
    prepared = []
    original = harness.boundary.prepare

    async def record_prepare(request):
        prepared.append(request)
        return await original(request)

    harness.boundary.prepare = record_prepare
    with pytest.raises(UnsafeToolInputError, match="凭证"):
        await harness.run()
    assert prepared == []
    assert harness.boundary.calls == []
    _assert_audited_rejection(harness)
    with pytest.raises(UnsafeToolInputError):
        await harness.agent.resume()
    assert not any(
        marker.encode() in path.read_bytes()
        for path in tmp_path.iterdir()
        if path.is_file()
    )


def _contaminated_call(location, marker):
    call = submit(request_id="safe-request")
    if location == "call_id":
        return replace(call, call_id=marker)
    if location == "tool_name":
        return replace(call, name=marker)
    if location == "argument":
        return submit(taunt=marker)
    return submit(request_id=marker)


def _assert_audited_rejection(harness):
    logs = read_llm_calls(harness.connection, "game")
    assert len(logs) == 1
    assert len(harness.provider.requests) == 1
    assert harness.agent.audit.cost_complete
    assert harness.agent.audit.known_cost_usd == PRICE.cost(Usage(100, 20, 10))
    assert harness.runtime.budget.snapshot() == Budget(
        time_left_ms=119995, queries_left=16, submits_left=2
    )
    assert harness.connection.execute("SELECT * FROM action_requests").fetchall() == []
    assert not any(event["type"] == "ToolCalled" for event in harness.events())
    assert not any(message.get("tool_calls") for message in harness.agent.history)


async def test_distinct_sensitive_call_ids_are_rejected_before_any_pairing(tmp_path):
    calls = (
        ToolInvocation("sk-" + uuid4().hex, "get_observation", {}),
        ToolInvocation("sk-" + uuid4().hex, "get_observation", {}),
    )
    harness = Harness(tmp_path / "call-ids.db", [(5, response(*calls))])
    with pytest.raises(UnsafeToolInputError):
        await harness.run()
    assert harness.boundary.calls == []
    _assert_audited_rejection(harness)
    logs = read_llm_calls(harness.connection, "game")
    assert len(logs[0].response["tool_calls"]) == 2
    assert calls[0].call_id not in str(logs)
    assert calls[1].call_id not in str(logs)
