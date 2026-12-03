import asyncio
import json
import os
from decimal import Decimal

import pytest

from pkddz.agents import ProviderRequest, ProviderResponse, TokenPrice, Usage
from pkddz.server.arena.arena_config import ArenaConfig
from pkddz.server.budget.arena_cost import ArenaBudgetError, ArenaLedger
from pkddz.server.providers.arena_provider import BudgetedProvider


def config(tmp_path):
    return ArenaConfig(ledger_path=tmp_path / "ledger.json")


def request(attempt):
    return ProviderRequest("logical", attempt, "fake-model", {}, (), ())


class FakeProvider:
    """显式单次响应或可取消假网络门，记录预留落盘后才真正进入。"""

    def __init__(self, ledger, usage):
        """真实账本与注入合成 usage。"""
        self.ledger = ledger
        self.usage = usage
        self.calls = 0
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.block = False

    async def complete(self, value):
        """每次真正调用都必须已在磁盘找到该 attempt。"""
        document = json.loads(self.ledger.path.read_text())
        assert any(
            value.attempt_id in game["reservations"]
            for game in document["games"].values()
        )
        self.calls += 1
        self.entered.set()
        if self.block:
            await self.release.wait()
        return ProviderResponse(usage=self.usage, raw={"synthetic": True})

    async def aclose(self):
        """本测试不拥有真实网络资源。"""


def wrapper(fake, ledger, game):
    return BudgetedProvider(
        fake,
        ledger,
        game,
        TokenPrice(Decimal("0.30"), Decimal("1.20"), Decimal("0.30")),
    )


async def test_three_seats_share_one_game_cap_and_settle_release(tmp_path):
    ledger = ArenaLedger(config(tmp_path))
    try:
        ledger.create("game", Decimal("0.50"))
        fake = FakeProvider(ledger, Usage(100, 10, 30))
        seats = [wrapper(fake, ledger, "game") for _index in range(3)]
        for index, seat in enumerate(seats):
            await seat.complete(request(str(index)))
        assert fake.calls == 3 and ledger.reserved == 0
        assert ledger.game("game")[1] == Decimal("0.000126")
        ledger.reserve("game", "held")
        with pytest.raises(ArenaBudgetError, match="budget exhausted"):
            await seats[1].complete(request("cannot-charge-another-seat"))
        assert fake.calls == 3
        assert ledger.reserved == Decimal("0.3024576")
    finally:
        ledger.close()


async def test_total_cap_survives_restart_and_cannot_reset_across_games(tmp_path):
    settings = config(tmp_path)
    ledger = ArenaLedger(settings)
    try:
        fake = FakeProvider(ledger, Usage(1_000_000, 2048))
        for index in range(6):
            game = str(index)
            ledger.create(game, Decimal("0.50"))
            await wrapper(fake, ledger, game).complete(request(game))
        assert ledger.spent == Decimal("1.8147456")
    finally:
        ledger.close()
    restored = ArenaLedger(settings)
    try:
        restored.create("next", Decimal("0.50"))
        fake = FakeProvider(restored, Usage(1, 1))
        with pytest.raises(ArenaBudgetError):
            await wrapper(fake, restored, "next").complete(request("next"))
        assert fake.calls == 0 and restored.spent == Decimal("1.8147456")
    finally:
        restored.close()


@pytest.mark.parametrize("cancel", [False, True])
async def test_unknown_usage_or_cancel_retains_reservation_globally(
    tmp_path, *, cancel
):
    settings = config(tmp_path)
    ledger = ArenaLedger(settings)
    try:
        ledger.create("first", Decimal("0.50"))
        ledger.create("second", Decimal("0.50"))
        fake = FakeProvider(ledger, None)
        fake.block = cancel
        task = asyncio.create_task(
            wrapper(fake, ledger, "first").complete(request("unknown"))
        )
        await fake.entered.wait()
        if cancel:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            assert (await task).usage is None
        with pytest.raises(ArenaBudgetError):
            await wrapper(fake, ledger, "second").complete(request("must-not-send"))
        assert fake.calls == 1 and ledger.spent is None
        assert ledger.reserved == ledger.worst_case
    finally:
        ledger.close()
    restored = ArenaLedger(settings)
    try:
        assert restored.spent is None and restored.reserved == restored.worst_case
        with pytest.raises(ArenaBudgetError):
            restored.reserve("second", "restart-cannot-reset")
    finally:
        restored.close()


def test_crash_with_unsettled_reservation_blocks_restart(tmp_path):
    settings = config(tmp_path)
    ledger = ArenaLedger(settings)
    ledger.create("game", Decimal("0.50"))
    ledger.reserve("game", "crashed-before-settlement")
    ledger.close()
    restored = ArenaLedger(settings)
    try:
        assert restored.data.blocked and restored.spent is None
    finally:
        restored.close()


def test_exclusive_lock_and_symlink_or_hardlink_rejected(tmp_path):
    settings = config(tmp_path)
    owner = ArenaLedger(settings)
    try:
        with pytest.raises(BlockingIOError):
            ArenaLedger(settings)
    finally:
        owner.close()
    linked = tmp_path / "linked.json"
    os.link(settings.ledger_path, linked)
    with pytest.raises(ValueError, match="single-link"):
        ArenaLedger(settings)
    linked.unlink()
    settings.ledger_path.unlink()
    settings.ledger_path.symlink_to(linked)
    with pytest.raises(OSError):
        ArenaLedger(settings)


def test_malformed_ledger_never_replaced_with_zero(tmp_path):
    settings = config(tmp_path)
    content = '{"version":1,"games":{},"games":{"lost":{}}}'
    settings.ledger_path.write_text(content)
    with pytest.raises(ValueError):
        ArenaLedger(settings)
    assert settings.ledger_path.read_text() == content


async def test_disk_failure_blocks_before_network_and_keeps_reservation(
    tmp_path, monkeypatch
):
    ledger = ArenaLedger(config(tmp_path))
    try:
        ledger.create("game", Decimal("0.50"))
        fake = FakeProvider(ledger, Usage(1, 1))
        monkeypatch.setattr(
            "pkddz.server.budget.arena_ledger_file._replace", failed_write
        )
        with pytest.raises(ArenaBudgetError, match="persistence"):
            await wrapper(fake, ledger, "game").complete(request("disk-failure"))
        assert fake.calls == 0 and ledger.reserved == ledger.worst_case
        assert ledger.data.blocked
    finally:
        ledger.close()


def failed_write(_path, _content):
    raise OSError("synthetic write failure")
