"""双阶段显式控制只恢复同owner/原T11，不重建预算。"""

import asyncio

import pytest
from tests.server.showmatch.showmatch_support import BOTS, bundle_at, start
from tests.show.showmatch_fixtures import BidTable

from pkddz.agents.bidding import bid_tools
from pkddz.agents.bots import bid_bots
from pkddz.engine import GameStatus
from pkddz.server.director.referee_models import RefereeError
from pkddz.server.providers.arena_provider import BotProvider


async def test_bid_pause_resume_preserves_account_time_and_domain_remaining(tmp_path):
    table = BidTable(tmp_path / "bid.json")
    try:
        await table.execute("unknown")
        before = table.runtime.budget.snapshot()
        await table.runner.pause("manual", cause="manual")
        suspended = table.game.state.records[-1].typed_payload()
        assert suspended.remaining_budget.queries_left > before.queries_left
        table.clock.advance(60000)
        assert table.runtime.budget.snapshot() == before
        await table.runner.resume()
        assert table.runtime.budget.snapshot() == before
        assert table.game.state.status == "ACTIVE"
    finally:
        table.close()


@pytest.mark.parametrize("phase", ["call", "rob", "reclaim"])
async def test_live_bid_control_pauses_same_account_then_resumes_without_sdk(
    tmp_path, monkeypatch, phase
):
    gate = PhaseGate(phase, bid_tools.BidPlayerBoundary.prepare)
    install_gate(monkeypatch, bid_tools.BidPlayerBoundary, "prepare", gate.prepare)
    if phase == "reclaim":
        install_rob_policy(monkeypatch)
    bundle, _ = await bundle_at(tmp_path, monkeypatch)
    try:
        result = await start(bundle, players=BOTS)
        await asyncio.wait_for(gate.entered.wait(), 5)
        game = bundle.showmatch.session.games[result.game_id]
        account = game.active
        budget = account.budget.snapshot()
        paused = await bundle.showmatch.session.control(result.game_id, "pause")
        assert paused.status == "paused" and game.active is account
        with pytest.raises(RefereeError):
            await start(bundle, players=BOTS)
        gate.release.set()
        await bundle.showmatch.session.control(result.game_id, "resume")
        assert game.turns[account.turn_id] is account
        assert account.budget.snapshot().submits_left <= budget.submits_left
    finally:
        gate.release.set()
        await bundle.close()


async def test_play_pause_resume_uses_original_controller_and_account(
    tmp_path, monkeypatch
):
    gate = PlayGate(BotProvider.complete)
    install_gate(monkeypatch, BotProvider, "complete", gate.complete)
    bundle, model = await bundle_at(tmp_path, monkeypatch)
    try:
        result = await start(bundle, players=BOTS)
        await asyncio.wait_for(gate.entered.wait(), 5)
        runtime = bundle.registry.game(result.game_id)
        account = runtime.turn_runtime()
        gate.runtime, gate.account = runtime, account
        paused = await bundle.showmatch.session.control(result.game_id, "pause")
        game = bundle.showmatch.session.games[result.game_id]
        assert paused.status == "paused" and game.bid.state.resume_status == "PLAYING"
        assert runtime.engine.state.status is GameStatus.SUSPENDED
        gate.release.set()
        await bundle.showmatch.session.control(result.game_id, "resume")
        await asyncio.wait_for(gate.resumed.wait(), 5)
        assert runtime.turn_runtime() is account
        assert game.play_task is bundle.controller.driver_task(result.game_id)
        assert model.requests == []
        await bundle.showmatch.session.control(result.game_id, "stop")
        assert game.bid.state.status == "STOPPED"
    finally:
        gate.after.set()
        gate.release.set()
        await bundle.close()


class PhaseGate:
    """在原工具预检前阻塞一次，取消时未产生付费HTTP。"""

    def __init__(self, phase, original):
        """只选择一个真实决策阶段。"""
        self.phase, self.original = phase, original
        self.once = True
        self.entered, self.release = asyncio.Event(), asyncio.Event()

    async def prepare(self, boundary, call):
        """取消不越过真实工具锁/预检。"""
        if self.once and boundary.binding.game.state.phase == self.phase:
            self.once = False
            self.entered.set()
            await self.release.wait()
        return await self.original(boundary, call)


class PlayGate:
    """真实BotProvider调用前后核验同回合账户，避免测试被自然推进竞态污染。"""

    def __init__(self, original):
        """保留原方法，第一次和恢复后的第二次各有一个门。"""
        self.original, self.count = original, 0
        self.entered, self.release = asyncio.Event(), asyncio.Event()
        self.resumed, self.after = asyncio.Event(), asyncio.Event()
        self.runtime, self.account = None, None

    async def complete(self, provider, request):
        """第二次完成前断言同一真实T11账户，然后仍委托原本地策略。"""
        self.count += 1
        if self.count == 1:
            self.entered.set()
            await self.release.wait()
        elif self.count == 2:
            assert self.runtime.turn_runtime() is self.account
            self.resumed.set()
            await self.after.wait()
        return await self.original(provider, request)


def install_rob_policy(monkeypatch):
    decide = bid_bots.decide_bid

    def rob_once(observation):
        call = decide(observation)
        if observation.phase == "rob" and observation.rob_count == 0:
            return type(call)(call.call_id, call.name, {"action": "rob"})
        return call

    monkeypatch.setattr(bid_bots, "decide_bid", rob_once)


def install_gate(monkeypatch, owner, name, callback):
    async def wrapped(instance, request):
        return await callback(instance, request)

    monkeypatch.setattr(owner, name, wrapped)
