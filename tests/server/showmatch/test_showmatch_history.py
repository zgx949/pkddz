"""任何重启都是history_readonly；归档丢坏只能封锁共享账本。"""

import asyncio
from dataclasses import replace
from decimal import Decimal

import pytest
from tests.server.arena_support import LocalSpeech
from tests.server.bootstrap.serve_support import REFEREE
from tests.server.showmatch.showmatch_support import BOTS, bundle_at, finish, start
from tests.show.showmatch_fixtures import STAMP, header

from pkddz.engine.bidding import bid_game
from pkddz.server.bootstrap.serve_config import load_manifest
from pkddz.server.director.referee_models import RefereeError
from pkddz.server.serve import ServeDependencies, create_serve_app
from pkddz.server.showmatch.live import showmatch_driver
from pkddz.server.showmatch.live.showmatch_runtime import ShowmatchGame
from pkddz.server.showmatch.showmatch_bridge import attach_play
from pkddz.server.showmatch.showmatch_history import reconcile
from pkddz.server.showmatch.showmatch_source import ShowmatchSource
from pkddz.store import showmatch


@pytest.mark.parametrize("damage", ["missing", "bad", "none"])
async def test_restart_never_attaches_history_and_missing_bad_archive_blocks(
    tmp_path, monkeypatch, damage
):
    bundle, model = await bundle_at(tmp_path, monkeypatch)
    result = await start(bundle, players=BOTS)
    game = await finish(bundle, result.game_id)
    path = game.owner.path
    await bundle.close()
    if damage == "missing":
        path.unlink()
    elif damage == "bad":
        path.write_text("{broken")
    new = create_serve_app(
        load_manifest(tmp_path / "serve.json"),
        REFEREE,
        dependencies=ServeDependencies(tts=LocalSpeech(tmp_path)),
    )
    await new.start()
    try:
        session = new.showmatch.session
        assert session.games == {} and session.current is None
        assert session.metadata(result.game_id) == ("history_readonly", None)
        assert new.arena.ledger.game_ids() == (result.game_id,)
        assert (new.arena.ledger.spent is None) == (damage != "none")
        with pytest.raises(RefereeError, match="history_readonly"):
            await session.control(result.game_id, "resume")
        if damage == "none":
            await check_readonly(new, result.game_id, path)
        assert model.requests == []
    finally:
        await new.close()
    assert new.arena.ledger.game_ids() == (result.game_id,)


async def test_get_on_unconfirmed_bridge_does_not_attach_repair_or_send(
    tmp_path, monkeypatch
):

    bundle, model = await bundle_at(tmp_path, monkeypatch)
    original = showmatch_driver.attach_play

    def fail_after(game, connection):
        original(game, connection)
        raise OSError("synthetic after attached before launch")

    monkeypatch.setattr(showmatch_driver, "attach_play", fail_after)
    try:
        result = await start(bundle, players=BOTS)
        game = bundle.showmatch.session.games[result.game_id]
        await asyncio.wait({game.task}, timeout=5)
        before = game.owner.path.read_bytes()
        source = ShowmatchSource(
            replace(
                bundle.showmatch.source.resources,
                metadata=lambda _id: ("history_readonly", None),
            )
        )
        live = await source.read(result.game_id)
        assert live.status == "history_readonly" and game.play_task is None
        assert bundle.controller.driver_task(result.game_id) is None
        assert bundle.registry.active_budget(result.game_id) is None
        assert game.owner.path.read_bytes() == before and model.requests == []
        reconcile(
            bundle.arena.ledger, bundle.database.path, bundle.showmatch.session.config
        )
        assert bundle.arena.ledger.spent == 0
    finally:
        await bundle.close()


async def check_readonly(new, game_id, path):
    before = path.read_bytes()
    live = await new.showmatch.source.read(game_id)
    assert live.status == "history_readonly"
    assert live.timeline is not None and live.thinking_physical_seat is None
    assert new.registry.active_budget(game_id) is None
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "phase",
    ["CREATED", "ACTIVE", "SUSPENDED", "LOCKED", "PREPARED", "PLAYING", "STOPPED"],
)
async def test_every_nonterminal_prefix_is_readonly_without_live_owner(
    tmp_path, monkeypatch, phase
):
    bundle, model = await bundle_at(tmp_path, monkeypatch)
    try:
        session = bundle.showmatch.session
        path = session.config.journal_dir / "showmatch-fixture.json"
        owner = showmatch.create_showmatch_journal(
            path, bid_game.create_bid_record(header(), STAMP)
        )
        game = ShowmatchGame(owner, session.resources.clock)
        prepare_prefix(game, bundle.database.connection, phase)
        session.ledger.create(game.game_id, Decimal("0.50"))
        owner.close()
        before = path.read_bytes()
        live = await bundle.showmatch.source.read(game.game_id)
        assert live.status == "history_readonly" and game.game_id not in session.games
        assert model.requests == [] and path.read_bytes() == before
        assert bundle.registry.active_budget(game.game_id) is None
        with pytest.raises(RefereeError, match="history_readonly"):
            await session.control(game.game_id, "resume")
    finally:
        await bundle.close()


def prepare_prefix(game, connection, phase):
    if phase == "CREATED":
        return
    game.bid.start(STAMP)
    if phase in ("LOCKED", "PREPARED", "PLAYING"):
        for action in ("call", "no_rob", "no_rob"):
            state = game.bid.state
            game.bid.submit(
                state.actor_seat,
                {
                    "decision_id": state.decision_id,
                    "request_id": f"r{state.decision_id}",
                    "action": action,
                },
                STAMP,
            )
    if phase == "PREPARED":
        game.bid.prepare_play(STAMP)
    if phase == "PLAYING":
        attach_play(game, connection)
    if phase == "SUSPENDED":
        game.bid.suspend(STAMP)
    if phase == "STOPPED":
        game.bid.stop(STAMP)
