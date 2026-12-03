"""S1领域事实与唯一T11活体预算/缓存的双层边界。"""

import pytest
from tests.show.showmatch_fixtures import BidTable

from pkddz.agents.bidding import bid_tools
from pkddz.agents.runtime.agent_clock import TurnRuntime
from pkddz.agents.runtime.agent_types import AgentFault, ToolInvocation
from pkddz.engine import Budget
from pkddz.store import showmatch


async def test_query_reserve_uses_outer_min_without_rewriting_domain_fact(tmp_path):
    table = BidTable(
        tmp_path / "bid.json",
        initial=Budget(time_left_ms=120000, queries_left=3, submits_left=2),
    )
    try:
        await table.execute("unknown")
        await table.execute("get_bid_rules", {"extra": 1})
        result = await table.execute("get_bid_observation")
        assert result.response["budget"]["queries_left"] == 0
        persisted = table.game.state.records[-1].typed_payload()
        assert persisted.tool == "get_bid_observation"
        assert persisted.response["budget"]["queries_left"] > 0
        assert (
            sum(item.type == "BidToolCalled" for item in table.game.state.records) == 1
        )
        assert table.gate.observation().budget.queries_left == 0
        with pytest.raises(AgentFault):
            await table.execute("get_bid_rules")
    finally:
        table.close()


async def test_submit_first_cache_bytes_and_zero_quota_replay(tmp_path):
    table = BidTable(
        tmp_path / "bid.json",
        initial=Budget(time_left_ms=120000, queries_left=3, submits_left=1),
    )
    args = {
        "decision_id": table.runtime.turn_id,
        "request_id": "stable",
        "action": "no_rob",
    }
    try:
        first = await table.execute("submit_bid", args)
        assert first.response["ok"] is False
        assert table.runtime.budget.snapshot().submits_left == 0
        cached = showmatch.thaw_json(table.owner.journal.request_cache[0].response)
        assert showmatch.digest(first.response) == showmatch.digest(cached)
        before = table.owner.path.read_bytes()
        assert (await table.execute("submit_bid", args)).response == first.response
        assert table.owner.path.read_bytes() == before
        with pytest.raises(AgentFault):
            await table.execute(
                "submit_bid", dict(args, request_id="new", action="call")
            )
        assert table.owner.path.read_bytes() == before
        table.game.suspend(table.stamp())
        assert (await table.execute("submit_bid", args)).response == first.response
        table.game.stop(table.stamp())
        assert (await table.execute("submit_bid", args)).response == first.response
    finally:
        table.close()


async def test_submit_errors_correction_conflict_and_old_decision_cache(tmp_path):
    table = BidTable(tmp_path / "bid.json")
    try:
        wrong = await table.execute(
            "submit_bid", {"action": "no_rob", "request_id": "bad"}
        )
        assert wrong.response["error_code"] == "ILLEGAL_BID_ACTION"
        fixed = await table.execute(
            "submit_bid", {"action": "call", "request_id": "fixed"}
        )
        assert fixed.accepted
        assert table.runtime.budget.snapshot().submits_left == 0
        conflict = await table.execute(
            "submit_bid", {"action": "no_call", "request_id": "fixed"}
        )
        assert conflict.response["error_code"] == "REQUEST_CONFLICT"
        assert not conflict.accepted
        assert table.owner.journal.request_cache[-1].response["ok"] is True
    finally:
        table.close()


def test_minimum_budget_cannot_increase_any_dimension():
    domain = Budget(time_left_ms=100, queries_left=8, submits_left=1)
    live = Budget(time_left_ms=20, queries_left=0, submits_left=2)
    assert bid_tools.minimum_budget(domain, live) == Budget(
        time_left_ms=20, queries_left=0, submits_left=1
    )


async def test_old_successful_cache_cannot_accept_current_decision_after_rebind(
    tmp_path,
):
    table = BidTable(tmp_path / "bid.json")
    try:
        raw = {"decision_id": 1, "request_id": "old-success", "action": "call"}
        first = await table.execute("submit_bid", raw)
        assert first.accepted
        for action in ("rob", "no_rob"):
            state = table.game.state
            table.game.submit(
                state.actor_seat,
                {
                    "decision_id": state.decision_id,
                    "request_id": f"other-{state.decision_id}",
                    "action": action,
                },
                table.stamp(),
            )
        table.runtime = TurnRuntime(table.game.state.decision_id, table.clock)
        table.gate.rebind(table.binding())
        result = await table.gate.prepare(ToolInvocation("replay", "submit_bid", raw))
        assert result.response == first.response and not result.accepted
        assert table.runtime.budget.snapshot().submits_left == 2
    finally:
        table.close()
