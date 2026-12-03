"""坏审计与历史封锁不能阻止不限额双模式开局。"""

import asyncio
from decimal import Decimal

import pytest
from tests.agents.tooling.tool_support import Clock
from tests.server.arena_support import LocalSpeech, client
from tests.server.bootstrap.serve_support import REFEREE
from tests.server.showmatch.showmatch_sdk_support import ScriptedSDK
from tests.server.showmatch.showmatch_support import (
    bundle_at,
    fail_write,
    finish,
    start,
    wait_bid,
)
from tests.server.showmatch.test_showmatch_budget import missing_usage

from pkddz.server.bootstrap.serve_config import load_manifest
from pkddz.server.serve import ServeDependencies, create_serve_app
from pkddz.store.audit import showmatch_audit


@pytest.mark.parametrize("initially_disabled", [False, True])
@pytest.mark.parametrize("mode", ["classic", "showmatch"])
async def test_bad_usage_history_does_not_block_paid_game_after_disable(
    tmp_path, monkeypatch, initially_disabled, mode
):
    model = ScriptedSDK()
    model.script.append(missing_usage)
    bundle, model = await bundle_at(
        tmp_path,
        monkeypatch,
        model=model,
        changes={
            "budget_limit_enabled": not initially_disabled,
        },
    )
    try:
        created = await start(bundle)
        old = await wait_bid(bundle, created.game_id)
        assert "UNACCOUNTED_USAGE" in old.owner.path.read_text()
        await bundle.showmatch.session.control(created.game_id, "stop")
        ledger = bundle.arena.ledger
        ledger.data.blocked = True
        async with client(bundle) as http:
            result = await http.post(
                "/api/arena/budget", json={"budget_limit_enabled": False}
            )
            assert result.status_code == 200
            assert not result.json()["spending_blocked"]
            reserved = ledger.reserved
            if mode == "showmatch":
                await complete_showmatch(bundle)
            else:
                model.session = None
                await complete_classic(bundle, http)
            assert ledger.reserved == reserved and ledger.spent > 0
            enabled = await http.post(
                "/api/arena/budget", json={"budget_limit_enabled": True}
            )
            assert enabled.status_code == 200 and enabled.json()["spending_blocked"]
            denied = await http.post("/api/arena/games", json={})
            assert denied.status_code == 503
    finally:
        await bundle.close()


async def complete_showmatch(bundle):
    created = await start(bundle, cap="0.000001")
    game = await finish(bundle, created.game_id)
    assert game.status() == "finished"
    live = await bundle.showmatch.source.read(created.game_id)
    assert live.calls > 0 and Decimal(live.cost_usd) > Decimal(live.game_cap_usd)
    assert not live.budget_limit_enabled and not live.spending_blocked
    assert live.spent_usd is not None


async def complete_classic(bundle, http):
    created = await http.post("/api/arena/games", json={})
    assert created.status_code == 201
    game_id = created.json()["active_game_id"]
    await asyncio.wait_for(bundle.arena.games[game_id].task, 20)
    assert bundle.arena.status()["status"] == "finished"


async def test_sdk_money_cap_is_bypassed_while_disabled(tmp_path, monkeypatch):
    bundle, model = await bundle_at(
        tmp_path, monkeypatch, changes={"budget_limit_enabled": False}
    )

    async def high_sdk_cost(_request, _observation):
        for provider in model.providers:
            provider.cost = Decimal("1001")

    model.before = high_sdk_cost
    try:
        await complete_showmatch(bundle)
        assert len(model.requests) > 6
    finally:
        await bundle.close()


async def test_pending_failed_audit_is_ignored_when_disabled(tmp_path, monkeypatch):
    bundle, _ = await bundle_at(tmp_path, monkeypatch)
    session = bundle.showmatch.session
    original = showmatch_audit.ShowmatchAuditSink.append_call
    monkeypatch.setattr(showmatch_audit.ShowmatchAuditSink, "append_call", fail_write)
    try:
        created = await start(bundle)
        await wait_bid(bundle, created.game_id)
        assert session.providers.pending()
        monkeypatch.setattr(showmatch_audit.ShowmatchAuditSink, "append_call", original)
        async with client(bundle) as http:
            result = await http.post(
                "/api/arena/budget", json={"budget_limit_enabled": False}
            )
            assert result.status_code == 200
        assert not session.providers.pending()
        await session.control(created.game_id, "stop")
        await complete_showmatch(bundle)
    finally:
        await bundle.close()


async def test_disabled_startup_skips_missing_archive_reconciliation(
    tmp_path, monkeypatch
):
    bundle, model = await bundle_at(
        tmp_path, monkeypatch, changes={"budget_limit_enabled": False}
    )
    try:
        ledger = bundle.arena.ledger
        ledger.create("showmatch-missing", Decimal("0.5"))
        ledger.data.blocked = True
        async with client(bundle) as http:
            assert (
                await http.post(
                    "/api/arena/budget",
                    json={
                        "budget_limit_enabled": False,
                    },
                )
            ).status_code == 200
        await complete_showmatch(bundle)
    finally:
        await bundle.close()
    restored = await restart_bundle(tmp_path, model)
    try:
        assert not restored.arena.ledger.limit_enabled
        assert restored.arena.status()["spent_usd"] is not None
        await complete_showmatch(restored)
    finally:
        await restored.close()


async def restart_bundle(tmp_path, model):
    manifest = load_manifest(tmp_path / "serve.json")
    manifest = manifest.model_copy(
        update={
            "arena": manifest.arena.model_copy(
                update={"budget_limit_enabled": True},
            )
        }
    )
    restored = create_serve_app(
        manifest,
        REFEREE,
        dependencies=ServeDependencies(clock=Clock(), tts=LocalSpeech(tmp_path)),
    )
    await restored.start()
    model.session = restored.showmatch.session
    return restored
