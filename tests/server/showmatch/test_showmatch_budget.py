"""同账本硬cap/Started顺序与真实SDK在途失败的封闭矩阵。"""

import asyncio
import json
from decimal import Decimal

import pytest
from tests.server.showmatch.showmatch_sdk_support import HTTPGate, ScriptedSDK, response
from tests.server.showmatch.showmatch_support import (
    bundle_at,
    fail_write,
    finish,
    start,
    wait_bid,
)

from pkddz.agents.audit.agent_messages import TOOL_REMINDER
from pkddz.engine.bidding import bid_events
from pkddz.server.director.referee_models import RefereeError
from pkddz.server.showmatch import showmatch_audit
from pkddz.server.showmatch.live import showmatch_driver


async def test_cap_refusal_has_no_started_no_http_and_no_fake_audit(
    tmp_path, monkeypatch
):
    bundle, model = await bundle_at(tmp_path, monkeypatch)
    try:
        result = await start(bundle, cap="0.000000000001")
        game = await wait_bid(bundle, result.game_id)
        assert model.requests == []
        assert not any(
            record.type in ("BidRequestStarted", "BidCallAudited")
            for record in game.owner.journal.records
        )
        assert bundle.arena.ledger.game(result.game_id)[:3] == (
            0,
            Decimal(0),
            Decimal(0),
        )
        assert game.error is not None
    finally:
        await bundle.close()


async def test_reserved_hook_failure_keeps_reservation_and_zero_http(
    tmp_path, monkeypatch
):
    bundle, model = await bundle_at(tmp_path, monkeypatch)
    monkeypatch.setattr(showmatch_audit.bid_tools, "append_bid", fail_write)
    try:
        result = await start(bundle)
        game = await wait_bid(bundle, result.game_id)
        assert model.requests == []
        calls, _cost, reserved, _cap = bundle.arena.ledger.game(result.game_id)
        assert calls == 1 and reserved > 0
        assert bundle.arena.ledger.spent is None
        assert not any(
            record.type == "BidRequestStarted" for record in game.owner.journal.records
        )
        assert game.failure is not None
    finally:
        monkeypatch.undo()
        await bundle.close()


async def missing_usage(request, _observation):
    return response(
        request,
        json.loads(request.content),
        ("submit_bid", {"action": "call"}),
        usage=False,
    )


async def test_unknown_usage_blocks_one_shared_ledger_no_hidden_sdk_retry(
    tmp_path, monkeypatch
):
    model = ScriptedSDK()
    model.script.append(missing_usage)
    bundle, _ = await bundle_at(tmp_path, monkeypatch, model=model)
    try:
        result = await start(bundle)
        game = await wait_bid(bundle, result.game_id)
        assert len(model.requests) == 1
        assert bundle.arena.ledger.spent is None
        assert bundle.arena.ledger.game(result.game_id)[2] > 0
        assert game.bid.state.status == "SUSPENDED"
        with pytest.raises(RefereeError):
            await bundle.showmatch.session.control(result.game_id, "resume")
        assert len(model.requests) == 1
    finally:
        await bundle.close()


async def test_settled_audit_failure_blocks_and_retains_pending(tmp_path, monkeypatch):
    bundle, model = await bundle_at(tmp_path, monkeypatch)
    monkeypatch.setattr(
        showmatch_audit.showmatch_audit.ShowmatchAuditSink, "append_call", fail_write
    )
    try:
        result = await start(bundle)
        game = await wait_bid(bundle, result.game_id)
        calls, cost, reserved, _cap = bundle.arena.ledger.game(result.game_id)
        assert calls == 1 and len(model.requests) == 1
        assert cost > 0 and reserved == 0
        assert bundle.arena.ledger.spent is None
        assert bundle.showmatch.session.providers.pending()
        assert any(
            record.type == "BidRequestStarted" for record in game.owner.journal.records
        )
        assert not any(
            record.type == "BidToolCalled" for record in game.owner.journal.records
        )
    finally:
        monkeypatch.undo()
        await bundle.close()


async def text_without_tool(request, _observation):
    # Empty content is a provider fault; valid text reaches the one-shot reminder.
    return response(request, json.loads(request.content), None, text="我再想一想。")


async def test_reminder_schema_fault_audit_before_fallback_and_same_game_id(
    tmp_path, monkeypatch
):
    model = ScriptedSDK()
    model.script.extend([text_without_tool, ("submit_bid", {"action": "invalid"})])
    gate = HTTPGate()
    bundle, _ = await bundle_at(tmp_path, monkeypatch, model=model)
    try:
        result = await start(bundle)
        game = await wait_bid(bundle, result.game_id)
        await asyncio.wait({game.play_task}, timeout=20)
        await asyncio.sleep(0)
        records = game.bid.state.records
        assert records[0].game_id == result.game_id
        starts = [r for r in records if r.type == "BidRequestStarted"]
        audits = [r for r in records if r.type == "BidCallAudited"]
        tools = [r for r in records if r.type == "BidToolCalled"]
        assert len(starts) == len(audits) and len(starts) >= 4
        reminder = json.loads(model.requests[1].content)["messages"][-1]
        assert reminder == {"role": "user", "content": TOOL_REMINDER}
        assert model.observations[0] == model.observations[1]
        assert (
            starts[0].seq < audits[0].seq < starts[1].seq < audits[1].seq < tools[0].seq
        )
        assert "供应商工具格式错误" in str(audits[1].payload)
        assert tools[0].typed_payload().ok is True
        assert any(
            isinstance(r.typed_payload(), bid_events.ActionAccepted) for r in records
        )
        assert all(item[0] == result.game_id for item in model.http_prefixes)
        assert bundle.arena.ledger.game(result.game_id)[0] == len(model.requests)
    finally:
        gate.release.set()
        await bundle.close()


async def no_call(request, observation):
    assert observation["phase"] == "call"
    return response(
        request, json.loads(request.content), ("submit_bid", {"action": "no_call"})
    )


async def test_three_deal_redeal_is_bounded_and_never_creates_canonical(
    tmp_path, monkeypatch
):
    model = ScriptedSDK()
    model.script.extend([no_call] * 9)
    bundle, _ = await bundle_at(tmp_path, monkeypatch, model=model)
    try:
        result = await start(bundle)
        game = await wait_bid(bundle, result.game_id)
        assert game.bid.state.status == "STOPPED" and game.bid.state.deal_attempt == 2
        assert game.bid.state.decision_id == 9
        assert len(model.requests) == 9
        assert game.play_task is None
        assert (
            bundle.registry.database.connection.execute(
                "SELECT count(*) FROM games WHERE id=?", (result.game_id,)
            ).fetchone()[0]
            == 0
        )
        assert bundle.arena.ledger.game(result.game_id)[0] == 9
    finally:
        await bundle.close()


async def test_no_tool_responses_fallback_without_faking_s1_query(
    tmp_path, monkeypatch
):
    model = ScriptedSDK()
    model.script.extend([None, None])
    bundle, _ = await bundle_at(tmp_path, monkeypatch, model=model)
    try:
        result = await start(bundle)
        game = await finish(bundle, result.game_id)
        assert len(model.requests) > 2 and game.status() == "finished"
        assert any("未返回工具调用" in str(r) for r in game.owner.journal.records)
        calls = [r for r in game.owner.journal.records if r.type == "BidToolCalled"]
        assert calls and all(r.payload["tool"] == "submit_bid" for r in calls)
    finally:
        await bundle.close()


async def test_bid_and_first_play_share_same_hard_cap_reservation(
    tmp_path, monkeypatch
):
    model = ScriptedSDK(bid_events.first_caller("s2"))
    bundle, _ = await bundle_at(tmp_path, monkeypatch, model=model)
    try:
        cap = bundle.arena.ledger.worst_case + Decimal("0.0001")
        result = await start(bundle, cap=format(cap, "f"))
        game = await wait_bid(bundle, result.game_id)
        await asyncio.wait({game.play_task}, timeout=5)
        await asyncio.sleep(0)
        assert len(model.requests) == 3
        assert all(o.get("seat_space") == "physical" for o in model.observations)
        assert game.bid.state.attached and game.status() == "error"
        assert game.failure is not None
        assert game.play_task is bundle.controller.driver_task(result.game_id)
        assert bundle.arena.ledger.game(result.game_id)[:3] == (
            3,
            Decimal("0.000126"),
            Decimal(0),
        )
    finally:
        await bundle.close()


async def test_redeals_reach_ten_decisions_without_second_cost_identity(
    tmp_path, monkeypatch
):
    from_bridge = []

    def stop_bridge(game, _connection):
        from_bridge.append(game.game_id)
        raise OSError("synthetic final locked bridge gate")

    model = ScriptedSDK()
    model.script.extend(
        [no_call] * 6
        + [
            ("submit_bid", {"action": action})
            for action in ("call", "rob", "rob", "rob")
        ]
    )
    bundle, _ = await bundle_at(tmp_path, monkeypatch, model=model)
    monkeypatch.setattr(showmatch_driver, "attach_play", stop_bridge)
    try:
        result = await start(bundle)
        game = await wait_bid(bundle, result.game_id)
        assert game.bid.state.deal_attempt == 2 and game.bid.state.decision_id == 10
        assert game.bid.state.status == "LOCKED" and game.bid.state.rob_count == 3
        assert len(model.requests) == 10 and from_bridge == [result.game_id]
        assert bundle.arena.ledger.game_ids() == (result.game_id,)
        assert bundle.arena.ledger.game(result.game_id)[0] == 10
    finally:
        await bundle.close()
