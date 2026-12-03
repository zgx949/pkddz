"""The 91 B1 in-flight guard and unpriced durable evidence remain independent."""

import asyncio
from decimal import Decimal

import pytest
from tests.server.budget.test_budget_limit import request

from pkddz.agents import ProviderResponse, Usage
from pkddz.server.arena.arena_config import ArenaConfig
from pkddz.server.budget.arena_budget import ArenaBudgetUpdate
from pkddz.server.budget.arena_cost import ArenaBudgetError, ArenaLedger
from pkddz.server.providers.gateway_provider import UnpricedProvider


class UnpricedGate:
    """One gated fake response, with no network or retry behavior."""

    def __init__(self):
        """Expose deterministic entry/release signals for the in-flight request."""
        self.entered, self.release = asyncio.Event(), asyncio.Event()
        self.calls = 0

    async def complete(self, _request):
        """Return valid token usage while keeping the actual price unknown."""
        self.calls += 1
        self.entered.set()
        await self.release.wait()
        return ProviderResponse(usage=Usage(20, 2))


async def test_inflight_enable_rejects_honestly_then_saves_on_failclosed(tmp_path):
    config = ArenaConfig(ledger_path=tmp_path / "ledger", budget_limit_enabled=False)
    ledger = ArenaLedger(config)
    gate = UnpricedGate()
    task = None
    try:
        ledger.create("game", Decimal("0.5"))
        provider = UnpricedProvider(gate, ledger, "game", None)
        task = asyncio.create_task(provider.complete(request("unpriced-1")))
        await gate.entered.wait()
        with pytest.raises(ValueError, match="在途"):
            ledger.update_budget(ArenaBudgetUpdate(budget_limit_enabled=True))
        assert not ledger.limit_enabled and ledger.has_unpriced
        gate.release.set()
        await task
        ledger.update_budget(ArenaBudgetUpdate(budget_limit_enabled=True))
        assert ledger.limit_enabled and ledger.spending_blocked and ledger.spent is None
        with pytest.raises(ArenaBudgetError, match="未定价"):
            await provider.complete(request("not-sent"))
        assert gate.calls == 1 and ledger.game("game")[0] == 1
    finally:
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        ledger.close()


async def test_unpriced_persistence_failure_never_sends(tmp_path, monkeypatch):
    config = ArenaConfig(ledger_path=tmp_path / "ledger", budget_limit_enabled=False)
    ledger = ArenaLedger(config)
    gate = UnpricedGate()
    try:
        ledger.create("game", Decimal("0.5"))
        monkeypatch.setattr(ledger._authority, "publish", fail_publish)
        provider = UnpricedProvider(gate, ledger, "game", None)
        with pytest.raises(ArenaBudgetError, match="persistence"):
            await provider.complete(request("no-send"))
        assert gate.calls == 0 and ledger.data.blocked
    finally:
        ledger.close()


def test_on_persists_failclosed_even_when_prior_off_known_cost_exceeds_caps(tmp_path):
    config = ArenaConfig(ledger_path=tmp_path / "ledger", budget_limit_enabled=False)
    ledger = ArenaLedger(config)
    try:
        ledger.create("mixed", Decimal("0.5"))
        ledger.start_unlimited("mixed", "known")
        ledger.finish_unlimited("mixed", "known", Decimal("3"))
        ledger.start_unpriced("mixed", "unknown", "synthetic-gateway")
        ledger.finish_unlimited("mixed", "unknown")
        ledger.update_budget(ArenaBudgetUpdate(budget_limit_enabled=True))
        assert ledger.limit_enabled and ledger.spending_blocked
        assert ledger.committed == Decimal("3") and ledger.spent is None
        assert ledger.config.total_cap_usd == Decimal("2")
        with pytest.raises(ArenaBudgetError):
            ledger.reserve("mixed", "blocked")
    finally:
        ledger.close()
    restored = ArenaLedger(config)
    try:
        assert restored.limit_enabled and restored.spending_blocked
        assert restored.committed == Decimal("3") and restored.spent is None
    finally:
        restored.close()


def fail_publish(_body):
    """A real persistence boundary failure must propagate without network."""
    raise OSError("synthetic durability failure")
