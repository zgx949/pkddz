"""T17 真实 T11 配额、预检/重放分离、失败归责及暂停语义。"""

import pytest
from tests.agents.tooling.tool_support import Table, transition

from pkddz.agents.tooling.tools import PlayerTools, ToolInputError, basic_content_filter
from pkddz.engine import (
    Budget,
    BudgetExhaustedError,
    GameBoundaryError,
    GameEngine,
    GameStatus,
    Seat,
    ToolCalled,
    TurnResumed,
    TurnSuspended,
    fold,
)
from pkddz.store import open_database, read_action_request


@pytest.fixture
def table(tmp_path, request):
    instance = Table(tmp_path / "budgets.db", initial=getattr(request, "param", None))
    yield instance
    instance.close()


async def test_own_16_query_limit_and_failure_counts(table):
    with pytest.raises(ToolInputError):
        await table.sessions[0].dispatch("list_legal_actions", {"page_size": 201})
    assert table.tools.turn_budget().snapshot().queries_left == 15
    assert isinstance(table.engine.state.events[-1], ToolCalled)
    assert table.engine.state.events[-1].payload.ok is False
    for _ in range(15):
        await table.sessions[0].dispatch("get_rules", {})
    before = table.engine.state
    with pytest.raises(BudgetExhaustedError):
        await table.sessions[0].dispatch("get_observation", {})
    assert table.engine.state == before
    assert table.tools.turn_budget().snapshot().queries_left == 0
    assert table.tools.turn_budget().snapshot().submits_left == 2


@pytest.mark.parametrize("seat", list(Seat))
async def test_three_seats_have_independent_turn_and_game_accounts(table, seat):
    if seat != Seat.LANDLORD:
        await table.submit(0, "3")
    if seat == Seat.FARMER_TWO:
        await table.submit(1, "PASS")
    active = table.tools.turn_budget()
    await table.sessions[seat].dispatch("get_observation", {})
    assert active.snapshot().queries_left == 15
    other = Seat((seat + 1) % 3)
    for _ in range(10):
        await table.sessions[other].dispatch("get_card_counter", {})
    assert active.snapshot().queries_left == 15
    assert table.tools.off_turn_queries(table.sessions[other]).remaining() == 0
    with pytest.raises(BudgetExhaustedError):
        await table.tools.session(other).dispatch("get_rules", {})
    assert table.tools.off_turn_queries(table.sessions[seat]).remaining() == 10


async def test_off_turn_limit_is_shared_across_turns_and_new_sessions(table):
    for _ in range(6):
        await table.sessions[2].dispatch("get_observation", {})
    await table.submit(0, "3")
    for _ in range(4):
        await table.tools.session(Seat.FARMER_TWO).dispatch("get_observation", {})
    with pytest.raises(BudgetExhaustedError):
        await table.sessions[2].dispatch("get_observation", {})
    await table.submit(1, "PASS")
    own = await table.sessions[2].dispatch("get_observation", {})
    assert own["budget"]["queries_left"] == 15
    assert table.tools.off_turn_queries(table.sessions[2]).remaining() == 0


@pytest.mark.parametrize("seat", [Seat.FARMER_ONE, Seat.FARMER_TWO])
async def test_failed_off_turn_query_counts_only_requesting_seat(table, seat):
    with pytest.raises(ToolInputError):
        await table.sessions[seat].dispatch("get_observation", {"seat": 0})
    assert table.tools.off_turn_queries(table.sessions[seat]).remaining() == 9
    assert table.tools.turn_budget().snapshot().queries_left == 16
    event = table.engine.state.events[-1]
    assert event.payload.seat == seat and event.payload.ok is False


@pytest.mark.parametrize(
    ("cards", "reason"),
    [
        ("?", "PARSE_ERROR"),
        ("XD", "NOT_IN_HAND"),
        ("34", "INVALID_PATTERN"),
        ("PASS", "MUST_PLAY"),
    ],
)
async def test_rule_failures_commit_one_submit_and_keep_one_correction(
    table, cards, reason
):
    before = table.engine.state.hands
    result = await table.submit(0, cards, "bad")
    assert result["reason_code"] == reason and result["attempts_left"] == 1
    assert "duplicate" not in result
    assert table.engine.state.hands == before
    assert table.tools.turn_budget().snapshot().submits_left == 1
    assert [event.type for event in table.engine.state.events[-2:]] == [
        "ToolCalled",
        "ActionRejected",
    ]
    original = table.tools.turn_budget()
    await table.submit(0, "3", "corrected")
    assert original.snapshot().submits_left == 0
    assert table.tools.turn_budget().snapshot().submits_left == 2


async def test_cannot_beat_and_second_invalid_forfeit_are_real_t10(table):
    await table.submit(0, "7777")
    account = table.tools.turn_budget()
    first = await table.submit(1, "8", "bad")
    assert first["reason_code"] == "CANNOT_BEAT"
    second = await table.submit(1, "8", "bad-again")
    assert second["attempts_left"] == 0
    assert table.engine.state.status == GameStatus.FORFEITED
    assert table.engine.state.result.payload.cause == "illegal_twice"
    assert account.snapshot().submits_left == 0
    assert fold(table.engine.state.events) == table.engine.state


@pytest.mark.parametrize(
    ("seat", "turn", "reason"),
    [
        (0, 0, "STALE_TURN"),
        (1, 0, "STALE_TURN"),
        (1, 1, "NOT_YOUR_TURN"),
    ],
)
async def test_prechecks_have_no_budget_events_cache_or_illegal_attempts(
    table, seat, turn, reason
):
    before = table.engine.state
    budget = table.tools.turn_budget().snapshot()
    result = await table.sessions[seat].dispatch(
        "submit_action", {"turn_id": turn, "request_id": "pre", "cards": "?"}
    )
    assert result["reason_code"] == reason and "duplicate" not in result
    assert table.engine.state == before
    assert table.tools.turn_budget().snapshot() == budget
    assert read_action_request(table.connection, "game", "pre") is None


async def test_owner_failure_replay_preserves_reason_attempts_and_cache(table):
    first = await table.submit(0, "?", "same")
    before = table.engine.state
    budget = table.tools.turn_budget().snapshot()
    replay = await table.sessions[0].dispatch(
        "submit_action", {"turn_id": 999, "request_id": "same", "cards": "3"}
    )
    assert replay == {**first, "duplicate": True}
    assert read_action_request(table.connection, "game", "same") == first
    assert table.engine.state == before
    assert table.tools.turn_budget().snapshot() == budget
    cross = await table.sessions[1].dispatch(
        "submit_action", {"turn_id": 999, "request_id": "same", "cards": "3"}
    )
    assert cross["reason_code"] == "NOT_YOUR_TURN"
    assert "duplicate" not in cross and "move" not in cross


async def test_uncached_preflight_request_can_later_execute_then_only_replay(table):
    stale = await table.sessions[0].dispatch(
        "submit_action", {"turn_id": 0, "request_id": "same", "cards": "?"}
    )
    assert stale["reason_code"] == "STALE_TURN"
    assert read_action_request(table.connection, "game", "same") is None
    accepted = await table.submit(0, "3", "same")
    assert accepted["ok"] is True and "duplicate" not in accepted
    before = table.engine.state
    assert await table.submit(0, "?", "same") == {**accepted, "duplicate": True}
    assert table.engine.state == before
    assert table.accounts.accounts[1].snapshot().submits_left == 1


async def test_terminal_replay_precedes_game_over_but_new_request_has_no_charge(table):
    first = await table.submit(0, "?", "first")
    await table.submit(0, "?", "second")
    before = table.engine.state
    account = table.accounts.accounts[1]
    budget = account.snapshot()
    replay = await table.submit(0, "3", "first")
    assert replay == {**first, "duplicate": True}
    rejected = await table.sessions[1].dispatch(
        "submit_action", {"turn_id": 0, "request_id": "new", "cards": "?"}
    )
    assert rejected["reason_code"] == "GAME_OVER" and "duplicate" not in rejected
    assert table.engine.state == before and account.snapshot() == budget


async def test_pause_blocks_new_execution_but_owner_can_replay_then_resume(table):
    first = await table.submit(0, "?", "first")
    account = table.tools.turn_budget()
    table.clock.advance(100)
    account.suspend()
    transition(table, TurnSuspended)
    frozen = account.snapshot()
    table.clock.advance(50000)
    assert await table.submit(0, "3", "first") == {**first, "duplicate": True}
    with pytest.raises(GameBoundaryError):
        await table.submit(0, "3", "new")
    with pytest.raises(GameBoundaryError):
        await table.sessions[1].dispatch("get_observation", {})
    assert account.snapshot() == frozen
    transition(table, TurnResumed)
    account.resume()
    table.clock.advance(25)
    observed = await table.sessions[0].dispatch("get_observation", {})
    assert observed["budget"]["time_left_ms"] == 119875
    assert observed["budget"]["queries_left"] == 15


@pytest.mark.parametrize(
    "table", [Budget(time_left_ms=100, queries_left=16, submits_left=2)], indirect=True
)
async def test_budget_exhausted_submit_has_frozen_t10_shape_and_replay(table):
    table.accounts.fault = "tool_budget"
    result = await table.submit(0, "3", "exhausted")
    assert result["reason_code"] == "BUDGET_EXHAUSTED"
    assert table.engine.state.status == GameStatus.FORFEITED
    assert await table.submit(0, "?", "exhausted") == {**result, "duplicate": True}


class FailFilter:
    """模拟执行前可证明没有落盘的平台故障或未知错误。"""

    def __init__(self, clock, error):
        """注入假时间及故障类型。"""
        self.clock = clock
        self.error = error

    def __call__(self, text):
        """第一次过滤失败，之后恢复。"""
        self.clock.advance(80)
        if self.error is not None:
            error = self.error
            self.error = None
            raise error("synthetic local failure")
        return basic_content_filter(text)


@pytest.mark.parametrize("error", [OSError, ValueError])
async def test_platform_retry_refunds_only_verified_attempt_unknown_does_not(
    table, error
):
    table.tools._filter = FailFilter(table.clock, error)
    account = table.tools.turn_budget()
    args = {"turn_id": 1, "request_id": "stable", "cards": "3", "taunt": "hello"}
    with pytest.raises(error):
        await table.sessions[0].dispatch("submit_action", args)
    assert table.engine.state.history == ()
    if error is OSError:
        assert account.snapshot().submits_left == 2
        assert account.snapshot().time_left_ms == 120000
        assert (await table.sessions[0].dispatch("submit_action", args))["ok"]
        assert account.snapshot().submits_left == 1
    else:
        assert account.snapshot().submits_left == 1
        assert account.snapshot().time_left_ms == 119920
        with pytest.raises(GameBoundaryError, match="未知执行"):
            await table.sessions[0].dispatch("submit_action", args)


async def test_runtime_and_database_reopen_preserve_replay_and_off_turn_quota(table):
    for _ in range(10):
        await table.sessions[1].dispatch("get_observation", {})
    first = await table.submit(0, "3333", "persisted")
    before = table.engine.state
    path = table.connection.execute("PRAGMA database_list").fetchone()[2]
    table.connection.close()
    table.connection = open_database(path)
    table.engine = GameEngine(table.connection, "game", table.accounts.context)
    table.tools = PlayerTools(table.connection, table.engine, table.accounts.budget_for)
    session = table.tools.session(Seat.LANDLORD)
    replay = await session.dispatch(
        "submit_action", {"turn_id": 999, "request_id": "persisted", "cards": "?"}
    )
    assert replay == {**first, "duplicate": True}
    assert table.engine.state == before
    assert (
        table.tools.off_turn_queries(table.tools.session(Seat.FARMER_ONE)).remaining()
        == 0
    )
    assert table.accounts.accounts[1].snapshot().submits_left == 1


async def test_full_real_game_finishes_and_keeps_winning_move_on_replay(table):
    final = None
    for rank in "34567":
        final = await table.submit(0, rank * 4)
        if not final["game_over"]:
            await table.submit(1, "PASS")
            await table.submit(2, "PASS")
    assert final["game_over"] is True
    assert table.engine.state.status == GameStatus.FINISHED
    assert table.engine.state.result.payload.scores == (2, -1, -1)
    request = table.engine.state.history[-1].payload.request_id
    before = table.engine.state
    replay = await table.submit(0, "?", request)
    assert replay == {**final, "duplicate": True}
    assert table.engine.state == before
