"""T17/T20 真实共享账户桥接：ToolExecution 唯一结算，真实 SQLite 控制路径。"""

from itertools import count

import pytest
from tests.agents.tooling.tool_support import Table, transition

from pkddz.agents.runtime.agent_execution import ToolExecution, queue_tool
from pkddz.agents.runtime.agent_retry import RetryRunner
from pkddz.agents.runtime.agent_types import (
    AgentFault,
    PlayerBoundary,
    RetryPolicy,
    ToolInvocation,
)
from pkddz.agents.tooling.tool_boundary import LifecycleBinding, PlayerToolBoundary
from pkddz.engine import (
    GameBoundaryError,
    GameStatus,
    Seat,
    ToolCalled,
    TurnBudget,
    TurnResumed,
    TurnSuspended,
    fold,
)


class Lifecycle:
    """真实可信组装：引擎上下文归责及类型化暂停/恢复事件。"""

    def __init__(self, table, seat):
        """绑定与会话相同的表和座位。"""
        self.table = table
        self.seat = seat
        self._binding = LifecycleBinding(
            table.tools.game_id,
            table.engine.state.turn.payload.turn_id,
            Seat(seat),
            table.engine,
            table.connection,
            table.tools.lock,
            table.tools.turn_budget(),
        )

    @property
    def binding(self):
        """固定且只读的真实身份见证。"""
        return self._binding

    async def fault(self, fault):
        """通过真实 T10 ExecutionContext.fault 写入冻结判罚。"""
        self.table.accounts.fault = fault.cause
        turn_id = self.table.engine.state.turn.payload.turn_id
        try:
            await self.table.engine.submit(
                self.seat, turn_id, f"trusted-fault-{turn_id}", "PASS"
            )
        finally:
            self.table.accounts.fault = None

    async def suspend(self, detail, *, cause):
        """写入真实暂停事实；T20 单独负责账户暂停。"""
        assert detail and cause in ("provider_error", "manual")
        transition(self.table, TurnSuspended)

    async def resume(self):
        """写入真实恢复事实。"""
        transition(self.table, TurnResumed)


class Bridge:
    """真实 T20 Runtime/RetryRunner/ToolExecution 与 T17 同一预算的测试组装。"""

    def __init__(self, table):
        """接管当前真实回合的唯一账户；不替换预算或工具实现。"""
        self.table = table
        turn_id = table.engine.state.turn.payload.turn_id
        self.runtime = table.accounts.runtimes[turn_id]
        self.session = table.sessions[table.engine.state.next_seat]
        self.boundary: PlayerBoundary = PlayerToolBoundary(
            self.session, self.runtime.budget, Lifecycle(table, self.session.seat)
        )
        self.runner = RetryRunner(self.runtime, self.boundary, RetryPolicy(), self.wait)
        self.identifiers = count()
        self.execution = ToolExecution(self.runner, self.new_id)

    def new_id(self):
        """生成互不复用的内部 attempt ID。"""
        return f"attempt-{next(self.identifiers)}"

    async def wait(self, milliseconds):
        """推进假时钟，不进行真实睡眠。"""
        self.table.clock.advance(milliseconds)

    async def execute(self, name, args):
        """经真实 T20 排队/预检/预留/执行/结算路径调用。"""
        call = ToolInvocation(self.new_id(), name, args)
        queued = queue_tool(call, self.runtime.turn_id, self.new_id)
        return await self.execution.execute(queued)


@pytest.fixture
def table(tmp_path):
    instance = Table(tmp_path / "bridge.db")
    yield instance
    instance.close()


@pytest.mark.parametrize("seat", list(Seat))
async def test_t20_and_standalone_queries_use_same_account_without_double_charge(
    table, seat
):
    if seat != Seat.LANDLORD:
        await table.submit(0, "3")
    if seat == Seat.FARMER_TWO:
        await table.submit(1, "PASS")
    bridge = Bridge(table)
    assert table.tools.turn_budget() is bridge.runtime.budget
    result = await bridge.execute("get_observation", {})
    assert result.response["my_seat"] == seat
    assert result.response["budget"]["queries_left"] == 15
    assert bridge.runtime.budget.snapshot().queries_left == 15
    await table.sessions[seat].dispatch("get_rules", {})
    assert bridge.runtime.budget.snapshot().queries_left == 14
    assert table.tools.off_turn_queries(table.sessions[seat]).remaining() == 10
    assert (
        sum(isinstance(event, ToolCalled) for event in table.engine.state.events[-2:])
        == 2
    )


async def test_t20_real_invalid_then_correction_charges_two_submits_total(table):
    bridge = Bridge(table)
    first = await bridge.execute("submit_action", {"request_id": "bad", "cards": "?"})
    assert first.response["reason_code"] == "PARSE_ERROR"
    assert not first.accepted and not first.terminal
    assert bridge.runtime.budget.snapshot().submits_left == 1
    second = await bridge.execute("submit_action", {"request_id": "good", "cards": "3"})
    assert second.accepted and not second.terminal
    assert bridge.runtime.budget.snapshot().submits_left == 0
    assert table.tools.turn_budget().snapshot().submits_left == 2
    assert fold(table.engine.state.events) == table.engine.state


async def test_t20_owner_replay_and_stale_preflight_do_not_reserve_or_log(table):
    bridge = Bridge(table)
    first = await bridge.execute("submit_action", {"request_id": "same", "cards": "3"})
    before = table.engine.state
    snapshot = bridge.runtime.budget.snapshot()
    repeated = await bridge.execute(
        "submit_action", {"turn_id": 999, "request_id": "same", "cards": "?"}
    )
    assert repeated.response == {**first.response, "duplicate": True}
    stale = await bridge.execute(
        "submit_action", {"turn_id": 0, "request_id": "stale", "cards": "?"}
    )
    assert stale.response["reason_code"] == "STALE_TURN"
    assert "duplicate" not in stale.response
    assert table.engine.state == before
    assert bridge.runtime.budget.snapshot() == snapshot


async def test_t20_exhausted_query_causes_real_t10_forfeit_without_second_reserve(
    table,
):
    bridge = Bridge(table)
    for _ in range(16):
        await bridge.execute("get_rules", {})
    with pytest.raises(AgentFault) as caught:
        await bridge.execute("get_observation", {})
    assert caught.value.cause == "tool_budget"
    await bridge.boundary.fault(caught.value)
    assert table.engine.state.status == GameStatus.FORFEITED
    assert table.engine.state.result.payload.cause == "tool_budget"
    assert bridge.runtime.budget.snapshot().queries_left == 0
    assert bridge.runtime.budget.snapshot().submits_left == 2


async def test_t20_retry_pause_uses_same_account_and_resume_excludes_wait(table):
    bridge = Bridge(table)
    table.clock.advance(20)
    await bridge.runner.pause("synthetic platform failure")
    assert table.engine.state.status == GameStatus.SUSPENDED
    frozen = bridge.runtime.budget.snapshot()
    table.clock.advance(90000)
    assert bridge.runtime.budget.snapshot() == frozen
    await bridge.runner.resume()
    assert table.engine.state.status == GameStatus.PLAYING
    table.clock.advance(30)
    result = await bridge.execute("get_observation", {})
    assert result.response["budget"]["time_left_ms"] == 119950
    assert result.response["budget"]["queries_left"] == 15
    before = table.engine.state
    await bridge.boundary.resume()
    assert table.engine.state == before


async def test_t20_real_time_exhaustion_uses_timeout_fault(table):
    bridge = Bridge(table)
    table.clock.advance(120000)
    with pytest.raises(AgentFault) as caught:
        await bridge.execute("get_observation", {})
    assert caught.value.cause == "timeout"
    await bridge.boundary.fault(caught.value)
    assert table.engine.state.status == GameStatus.FORFEITED
    assert table.engine.state.result.payload.cause == "timeout"
    assert bridge.runtime.budget.snapshot().queries_left == 16


async def test_old_bridge_cannot_suspend_or_fault_the_next_seat(table):
    bridge = Bridge(table)
    await bridge.execute("submit_action", {"request_id": "ok", "cards": "3"})
    before = table.engine.state
    await bridge.boundary.suspend("late cancellation", cause="manual")
    await bridge.boundary.fault(AgentFault("timeout"))
    assert table.engine.state == before


async def test_bridge_does_not_resume_external_or_replaced_pause(table):
    bridge = Bridge(table)
    transition(table, TurnSuspended)
    await bridge.boundary.suspend("already external", cause="manual")
    with pytest.raises(GameBoundaryError, match="不拥有"):
        await bridge.boundary.resume()
    transition(table, TurnResumed)
    await bridge.boundary.suspend("own", cause="manual")
    transition(table, TurnResumed)
    transition(table, TurnSuspended)
    with pytest.raises(GameBoundaryError, match="替换"):
        await bridge.boundary.resume()


def test_bridge_rejects_a_second_budget_and_a_non_owner(table):
    with pytest.raises(GameBoundaryError, match="同一个预算"):
        PlayerToolBoundary(
            table.sessions[0], TurnBudget(table.clock), Lifecycle(table, 0)
        )
    with pytest.raises(GameBoundaryError):
        PlayerToolBoundary(
            table.sessions[1], table.tools.turn_budget(), Lifecycle(table, 1)
        )
