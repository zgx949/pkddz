"""DB前排干持续写者，DB后关SDK/sidecar/ledger；失败能显式retry。"""

import asyncio
import sqlite3

import pytest
from tests.server.showmatch.showmatch_sdk_support import HTTPGate, ScriptedSDK
from tests.server.showmatch.showmatch_support import bundle_at, fail_opening_at, start

from pkddz.server.bootstrap.serve_hooks import CloseHooks
from pkddz.server.director.referee_models import RefereeError
from pkddz.server.showmatch.live.showmatch_provider import ProviderCleanup


async def test_unjoined_bid_blocks_database_close_and_retries_owned_task(
    tmp_path, monkeypatch
):
    model, gate = ScriptedSDK(), HTTPGate(swallow=True)
    model.before = gate
    bundle, _ = await bundle_at(tmp_path, monkeypatch, model=model)
    result = await start(bundle)
    await gate.entered.wait()
    session = bundle.showmatch.session
    session.controls.timeout = 0.01
    game = session.games[result.game_id]
    task, connection = game.task, bundle.database.connection
    try:
        with pytest.raises(RefereeError):
            await bundle.close()
        assert not task.done() and game.task is task
        assert game.owner.validate() == game.owner.journal
        assert connection.execute("SELECT 1").fetchone()[0] == 1
        assert session.admission.owner_id == game.game_id
        assert not model.providers[0].client.is_closed
        gate.release.set()
        await asyncio.wait({task}, timeout=5)
        await bundle.close()
        assert task.done() and model.providers[0].client.is_closed
        with pytest.raises(sqlite3.ProgrammingError):
            connection.execute("SELECT 1")
    finally:
        gate.release.set()
        await bundle.close()


async def test_sdk_close_failure_retains_cleanup_and_can_retry(tmp_path, monkeypatch):
    bundle, _ = await bundle_at(tmp_path, monkeypatch)
    providers = bundle.showmatch.session.providers
    calls = []

    async def close():
        calls.append("close")
        if calls.count("close") == 1:
            raise OSError("synthetic close")

    async def inner():
        calls.append("inner")

    cleanup = ProviderCleanup(close, inner)
    providers.cleanups.append(cleanup)
    with pytest.raises(OSError):
        await bundle.close()
    assert not cleanup.complete and providers.close_task.done()
    await bundle.close()
    assert cleanup.complete and calls == ["close", "inner", "close"]


async def test_quiesce_is_before_controller_db_then_sdk_journal_ledger(
    tmp_path, monkeypatch
):
    bundle, _ = await bundle_at(tmp_path, monkeypatch)
    order = []
    session = bundle.showmatch.session
    original_quiesce, original_close = session.quiesce, bundle.controller.close
    original_sdk, original_arena = session.providers.aclose, bundle.arena.aclose

    async def quiesce():
        assert bundle.database.connection.execute("SELECT 1").fetchone()[0] == 1
        order.append("bid_quiesce")
        await original_quiesce()

    async def controller_close():
        order.append("controller_db")
        await original_close()

    async def sdk_close():
        order.append("sdk_journal")
        with pytest.raises(sqlite3.ProgrammingError):
            bundle.database.connection.execute("SELECT 1")
        await original_sdk()

    async def arena_close():
        order.append("ledger")
        await original_arena()

    monkeypatch.setattr(session, "quiesce", quiesce)
    monkeypatch.setattr(bundle.controller, "close", controller_close)
    monkeypatch.setattr(session.providers, "aclose", sdk_close)
    monkeypatch.setattr(bundle.arena, "aclose", arena_close)
    # 第五槽冻结的bound method在装配时取得，显式替换同类型hook值。

    bundle.lifecycle._hooks = CloseHooks(quiesce, bundle.lifecycle._after_close)
    await bundle.close()
    assert order == ["bid_quiesce", "controller_db", "sdk_journal", "ledger"]


async def test_initialization_block_write_failure_keeps_close_owned_and_retryable(
    tmp_path, monkeypatch
):
    bundle, model = await bundle_at(tmp_path, monkeypatch)
    session = bundle.showmatch.session
    connection = bundle.database.connection
    try:
        with monkeypatch.context() as fault:
            fail_opening_at(session, fault, "ledger_persistent")
            with pytest.raises(RefereeError):
                await start(bundle)
            opening = session.openings[session.current]
            assert opening.failure is not None and opening.block_failure is not None
            assert opening.metadata()[0] == "error" and not opening.blocking_confirmed
            assert session.status(opening.game_id).cursor is None
            with pytest.raises(RefereeError):
                await session.control(opening.game_id, "stop")
            with pytest.raises(RefereeError):
                await bundle.close()
            assert connection.execute("SELECT 1").fetchone()[0] == 1
            assert not opening.stopped and model.requests == []
        await bundle.close()
        assert opening.blocking_confirmed and session.ledger.spent is None
        assert opening.block_failure is not None
        assert session.ledger.game_ids() == (opening.game_id,)
        assert not opening.path.exists() and model.requests == []
        with pytest.raises(sqlite3.ProgrammingError):
            connection.execute("SELECT 1")
    finally:
        await bundle.close()
