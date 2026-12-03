"""重试链使用剩余绝对deadline，人工取消仍保留显式核销保护。"""

import asyncio
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest
from tests.server.budget.test_arena_cost import FakeProvider, config, request, wrapper

from pkddz.agents import RetryPolicy, TurnRuntime, Usage
from pkddz.agents.runtime.agent_retry import RetryRunner
from pkddz.agents.runtime.agent_types import ProviderSuspended
from pkddz.engine import Budget
from pkddz.server.budget.arena_cost import ArenaLedger


async def zero_wait(_milliseconds):
    await asyncio.sleep(0)


async def test_remaining_deadline_cancels_request_and_conservatively_settles(tmp_path):
    ledger = ArenaLedger(config(tmp_path))
    ledger.create("game", Decimal("0.50"))
    fake = FakeProvider(ledger, Usage(1, 1))
    fake.block = True
    runtime = TurnRuntime(
        1,
        lambda: 0,
        Budget(
            time_left_ms=20,
            queries_left=16,
            submits_left=2,
        ),
    )
    boundary = AsyncMock()
    runner = RetryRunner(
        runtime,
        boundary,
        RetryPolicy(
            3,
            400,
            1200,
            respect_deadline=True,
        ),
        zero_wait,
    )
    try:
        with pytest.raises(ProviderSuspended, match="时限"):
            await asyncio.wait_for(
                runner.run(
                    lambda: wrapper(fake, ledger, "game").complete(request("deadline"))
                ),
                1,
            )
        assert fake.calls == 1 and ledger.reserved == 0
        assert ledger.spent == ledger.worst_case and not ledger.data.blocked
        assert runner.is_suspended
        boundary.suspend.assert_awaited_once()
    finally:
        ledger.close()
