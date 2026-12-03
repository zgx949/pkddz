"""T20 专属验收：驱动循环、可纠正提交、会话与真实判罚。"""

import pytest
from tests.agents.runtime.base_fixtures import Harness, response, submit

from pkddz.agents.runtime.agent_clock import TurnRuntime
from pkddz.agents.runtime.agent_types import ToolInvocation
from pkddz.agents.runtime.base import TurnOutcome
from pkddz.engine import Budget, GameStatus
from pkddz.store import read_llm_calls


async def test_normal_tools_and_submit_use_real_budget_sqlite(tmp_path):
    query = ToolInvocation("observation-call", "get_observation", {})
    harness = Harness(
        tmp_path / "normal.db",
        [
            (30, response(query)),
            (20, response(submit())),
        ],
    )
    assert await harness.run() == TurnOutcome.ACCEPTED
    assert harness.runtime.budget.snapshot() == Budget(
        time_left_ms=119950, queries_left=15, submits_left=1
    )
    events = harness.events()
    assert [event["type"] for event in events][-3:] == [
        "ToolCalled",
        "ActionPlayed",
        "TurnStarted",
    ]
    assert len(read_llm_calls(harness.connection, "game")) == 2
    first, second = harness.provider.requests
    assert first.messages[1]["observation"]["my_hand"] == "33334444555566667777"
    assert second.messages[-1]["role"] == "tool"
    arguments = harness.boundary.calls[-1].arguments
    assert arguments["turn_id"] == 1
    assert 0 < len(arguments["request_id"]) <= 64
    assert "seat" not in arguments


async def test_first_illegal_then_correction_is_two_new_calls(tmp_path):
    harness = Harness(
        tmp_path / "correction.db",
        [
            (5, response(submit("PASS"))),
            (7, response(submit("3"))),
        ],
    )
    assert await harness.run() == TurnOutcome.ACCEPTED
    calls = harness.boundary.calls
    assert calls[0].arguments["request_id"] != calls[1].arguments["request_id"]
    assert harness.runtime.budget.snapshot().submits_left == 0
    assert harness.boundary.faults == []
    rejected = [
        event for event in harness.events() if event["type"] == "ActionRejected"
    ]
    assert len(rejected) == 1
    assert rejected[0]["payload"]["attempts_left"] == 1
    second_input = harness.provider.requests[1].messages
    assert second_input[-1]["result"]["reason_code"] == "MUST_PLAY"


async def test_twice_illegal_forfeits_through_real_t10_once(tmp_path):
    harness = Harness(
        tmp_path / "illegal.db",
        [
            (0, response(submit("PASS"))),
            (0, response(submit("PASS"))),
        ],
    )
    assert await harness.run() == TurnOutcome.TERMINAL
    assert harness.boundary.engine.state.status == GameStatus.FORFEITED
    faults = [event for event in harness.events() if event["type"] == "GameForfeited"]
    assert len(faults) == 1
    assert faults[0]["payload"]["cause"] == "illegal_twice"
    assert faults[0]["payload"]["scores"] == [-2, 1, 1]
    assert harness.boundary.faults == []


async def test_text_only_reminds_once_then_real_no_submit_fault(tmp_path):
    harness = Harness(
        tmp_path / "text.db",
        [
            (5, response(text="我准备出牌")),
            (5, response(text="仍然只说话")),
        ],
    )
    assert await harness.run() == TurnOutcome.FORFEITED
    assert harness.boundary.faults == ["no_submit"]
    assert harness.runtime.budget.snapshot().queries_left == 14
    reminders = [
        message
        for message in harness.agent.history
        if message.get("content", "").startswith("请调用工具")
    ]
    assert len(reminders) == 1
    assert harness.events()[-1]["payload"]["cause"] == "no_submit"


async def test_text_reminder_can_be_followed_by_valid_submit(tmp_path):
    harness = Harness(
        tmp_path / "reminder.db",
        [
            (0, response(text="思考")),
            (0, response(submit())),
        ],
    )
    assert await harness.run() == TurnOutcome.ACCEPTED
    assert harness.runtime.budget.snapshot().queries_left == 15
    assert len(harness.provider.requests) == 2


@pytest.mark.parametrize("remaining", [0, 1])
async def test_timeout_entry_and_response_are_real_forfeits(tmp_path, remaining):
    initial = Budget(time_left_ms=remaining, queries_left=16, submits_left=2)
    harness = Harness(
        tmp_path / "timeout.db", [(2, response(submit()))], initial=initial
    )
    assert await harness.run() == TurnOutcome.FORFEITED
    assert harness.boundary.faults == ["timeout"]
    assert harness.boundary.engine.state.status == GameStatus.FORFEITED
    assert len(harness.provider.requests) == remaining


@pytest.mark.parametrize("kind", ["query", "submit", "text"])
async def test_budget_exhaustion_is_player_fault(tmp_path, kind):
    initial = Budget(time_left_ms=120000, queries_left=0, submits_left=0)
    result = response(submit())
    if kind == "query":
        result = response(ToolInvocation("query", "get_observation", {}))
    if kind == "text":
        result = response(text="没有工具")
    harness = Harness(tmp_path / "budget.db", [(1, result)], initial=initial)
    assert await harness.run() == TurnOutcome.FORFEITED
    assert harness.boundary.faults == ["tool_budget"]
    assert harness.events()[-1]["payload"]["cause"] == "tool_budget"


async def test_multiple_calls_stop_after_accepted_submit(tmp_path):
    ignored = ToolInvocation("not-executed", "get_observation", {})
    harness = Harness(tmp_path / "multi.db", [(0, response(submit(), ignored))])
    assert await harness.run() == TurnOutcome.ACCEPTED
    assert len(harness.boundary.calls) == 1
    assert harness.runtime.budget.snapshot().submits_left == 1
    assistant = next(
        message
        for message in harness.agent.history
        if message.get("role") == "assistant"
    )
    assert len(assistant["tool_calls"]) == 1
    assert assistant["tool_calls"][0]["id"] == "submit-call"
    logged = read_llm_calls(harness.connection, "game")[0]
    assert len(logged.response["tool_calls"]) == 2


async def test_trusted_replay_does_not_execute_or_charge(tmp_path):
    duplicate = submit("PASS", request_id="same-request", turn_id=1)
    harness = Harness(
        tmp_path / "replay.db",
        [
            (0, response(duplicate)),
            (0, response(duplicate)),
            (0, response(submit())),
        ],
    )
    assert await harness.run() == TurnOutcome.ACCEPTED
    assert len(harness.boundary.calls) == 2
    assert harness.runtime.budget.snapshot().submits_left == 0
    events = harness.events()
    rejected = [event for event in events if event["type"] == "ActionRejected"]
    assert len(rejected) == 1
    replayed = harness.provider.requests[2].messages[-1]["result"]
    assert replayed["reason_code"] == "MUST_PLAY"
    assert set(replayed) == {"ok", "reason_code", "message", "attempts_left"}


async def test_history_is_local_and_new_game_has_no_old_messages(tmp_path):
    first = Harness(tmp_path / "first.db", [(0, response(submit(), text="OWN-MARKER"))])
    assert await first.run() == TurnOutcome.ACCEPTED
    second = Harness(
        tmp_path / "second.db", [(0, response(submit()))], game_id="second"
    )
    assert await second.run() == TurnOutcome.ACCEPTED
    assert "OWN-MARKER" in str(first.agent.history)
    assert "OWN-MARKER" not in str(second.provider.requests)
    copied = first.agent.history
    copied[0]["content"] = "mutated"
    assert first.agent.history[0]["content"] != "mutated"


async def test_next_turn_keeps_own_history_and_rejects_account_replacement(tmp_path):
    harness = Harness(
        tmp_path / "history.db",
        [
            (0, response(submit(), text="my previous turn")),
            (0, response(submit("4"))),
        ],
    )
    assert await harness.run() == TurnOutcome.ACCEPTED
    # 自己的下一回合由已有真实引擎推进，其他座位只进行合法 PASS。
    engine = harness.boundary.engine
    await engine.submit(type(harness.identity.seat)(1), 2, "farmer1", "PASS")
    await engine.submit(type(harness.identity.seat)(2), 3, "farmer2", "PASS")
    runtime = TurnRuntime(4, harness.clock)
    harness.boundary.runtime = runtime
    harness.clock.budget = runtime.budget
    observation = harness.observation()
    assert await harness.agent.run_turn(runtime, observation, harness.policy) == (
        TurnOutcome.ACCEPTED
    )
    assert "my previous turn" in str(harness.provider.requests[-1].messages)
    with pytest.raises(ValueError, match="递增"):
        await harness.agent.run_turn(
            TurnRuntime(4, harness.clock), observation, harness.policy
        )


@pytest.mark.parametrize("field", ["game_id", "my_seat", "turn_id"])
async def test_identity_mismatch_rejected_before_provider(tmp_path, field):
    harness = Harness(tmp_path / "identity.db", [])
    observation = await harness.start()
    observation[field] = "wrong"
    with pytest.raises(ValueError):
        await harness.agent.run_turn(harness.runtime, observation, harness.policy)
    assert harness.provider.requests == []


async def test_same_runtime_completed_replay_does_not_call_provider(tmp_path):
    harness = Harness(tmp_path / "done.db", [(0, response(submit()))])
    observation = await harness.start()
    assert await harness.agent.run_turn(
        harness.runtime, observation, harness.policy
    ) == (TurnOutcome.ACCEPTED)
    assert await harness.agent.run_turn(
        harness.runtime, observation, harness.policy
    ) == (TurnOutcome.ACCEPTED)
    assert len(harness.provider.requests) == 1


async def test_observation_private_structure_is_rejected(tmp_path):
    harness = Harness(tmp_path / "private.db", [])
    observation = await harness.start()
    observation["hands"] = ["OTHER-PRIVATE-HAND"]
    with pytest.raises(ValueError, match="私有"):
        await harness.agent.run_turn(harness.runtime, observation, harness.policy)
    assert harness.provider.requests == []


async def test_schema_and_settings_are_copied_per_attempt(tmp_path):
    harness = Harness(tmp_path / "settings.db", [(0, response(submit()))])
    assert await harness.run() == TurnOutcome.ACCEPTED
    request = harness.provider.requests[0]
    request.params["reasoning_effort"] = "changed"
    assert harness.settings.params["reasoning_effort"] == "synthetic"
