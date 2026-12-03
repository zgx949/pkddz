"""真实BidBoundary/BaseAgent/DeepSeek SDK/原GameEngine/RuntimeController整局。"""

import asyncio
import json
from dataclasses import replace

import httpx2
import pytest
from tests.server.showmatch.showmatch_sdk_support import ScriptedSDK
from tests.server.showmatch.showmatch_support import (
    BOTS,
    PublicationFault,
    bundle_at,
    finish,
    start,
)

from pkddz.agents import BaseAgent
from pkddz.engine import GameStatus
from pkddz.engine.bidding import bid_events, bid_reducer
from pkddz.server.director.referee_models import RefereeError
from pkddz.server.showmatch.live.showmatch_provider import ShowmatchProviders
from pkddz.store import read_game, showmatch


@pytest.mark.parametrize("landlord", [0, 1, 2])
async def test_real_two_phase_full_game_maps_identity_cards_and_shared_ledger(
    tmp_path, monkeypatch, landlord
):
    model = ScriptedSDK(landlord)
    bundle, _ = await bundle_at(
        tmp_path, monkeypatch, model=model, seed=f"s2-L{landlord}"
    )
    try:
        result = await start(bundle)
        game = await finish(bundle, result.game_id)
        assert game.error is None, repr(game.failure)
        check_real_identity(bundle, game, landlord)
        for observation in model.observations:
            if observation.get("seat_space") == "physical":
                assert len(observation["my_hand"]) == 17
                assert observation["bottom_cards"] is None
                assert "seed" not in json.dumps(observation)
                assert "hands" not in observation
        live = await bundle.showmatch.source.read(result.game_id)
        assert live.status == "finished"
        assert live.timeline.format == "pkddz-showmatch-timeline/v1"
        assert "seed" not in live.model_dump_json()
    finally:
        await bundle.close()
    assert all(provider.client.is_closed for provider in model.providers)


def check_real_identity(bundle, game, landlord):
    state = bid_reducer.fold_bid(game.owner.journal.records)
    assert state.status == "FINISHED"
    assert state.landlord_physical_seat == landlord
    mapping = tuple((landlord + index) % 3 for index in range(3))
    assert state.engine_to_physical == mapping
    runtime = bundle.registry.game(game.game_id)
    assert runtime.engine.state.status is GameStatus.FINISHED
    dealt = runtime.engine.state.events[1].payload
    assert tuple(dealt.hands[0]) == tuple(
        sorted((*state.hands[landlord], *state.bottom))
    )
    assert tuple(dealt.hands[1]) == state.hands[mapping[1]]
    assert runtime.engine.state.created.payload.seat_map == {
        str(index): state.header.roster[physical].participant_id
        for index, physical in enumerate(mapping)
    }
    assert all(isinstance(agent, BaseAgent) for agent in game.agents.values())
    assert bundle.arena.ledger is bundle.showmatch.session.ledger
    assert bundle.arena.admission is bundle.showmatch.session.admission
    assert bundle.controller.driver_task(game.game_id) is game.play_task
    finished = state.records[-1].typed_payload()
    assert isinstance(finished, bid_events.Finished)
    assert sum(finished.show_scores) == 0
    assert finished.official_scores_engine in ((2, -1, -1), (-2, 1, 1))


@pytest.mark.parametrize("position", ["before", "after"])
async def test_real_finished_sql_publication_failure_is_owned_and_explicitly_retryable(
    tmp_path, monkeypatch, position
):
    bundle, model = await bundle_at(tmp_path, monkeypatch)
    session, loop, leaks = bundle.showmatch.session, asyncio.get_running_loop(), []
    previous = loop.get_exception_handler()
    loop.set_exception_handler(lambda _loop, context: leaks.append(context))
    fault = PublicationFault("ShowmatchFinished", position)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(showmatch, "append_showmatch_batch", fault)
            result = await start(bundle)
            game = await finish(bundle, result.game_id)
            await asyncio.sleep(0)
            assert (
                read_game(bundle.database.connection, game.game_id).status == "FINISHED"
            )
            assert game.play_task.done() and game.play_task.exception() is None
            assert game.error == "Showmatch finish unconfirmed"
            assert isinstance(game.failure, OSError) and fault.failures == 1
            assert leaks == []
            with pytest.raises(RefereeError):
                await bundle.arena.create(BOTS, 1, bundle.arena.config.game_cap_usd)
        calls, failure = len(model.requests), game.failure
        result = await session.control(game.game_id, "stop")
        assert result.status == "finished" and result.cursor is not None
        assert game.error is None and game.failure is failure
        assert len(model.requests) == calls and leaks == []
        assert (
            sum(
                record.type == "ShowmatchFinished"
                for record in game.owner.journal.records
            )
            == 1
        )
    finally:
        await bundle.close()
        loop.set_exception_handler(previous)


async def fail_play_http(request, observation):
    if observation.get("seat_space") != "physical":
        raise httpx2.ConnectError("offline play transport unavailable", request=request)


def disable_play_fallback(monkeypatch):
    """显式测试旧暂停结果的发布失败；生产默认仍开启本回合保底。"""
    original = ShowmatchProviders._play_settings

    def settings(*args):
        return replace(original(*args), fallback=None)

    monkeypatch.setattr(ShowmatchProviders, "_play_settings", settings)


async def test_real_suspended_play_publication_failure_is_owned_without_callback_leak(
    tmp_path, monkeypatch
):
    disable_play_fallback(monkeypatch)
    model = ScriptedSDK()
    model.before = fail_play_http
    bundle, _ = await bundle_at(
        tmp_path,
        monkeypatch,
        model=model,
        changes={
            "game_cap_usd": "10",
            "total_cap_usd": "100",
        },
    )
    session, loop, leaks = bundle.showmatch.session, asyncio.get_running_loop(), []
    previous = loop.get_exception_handler()
    loop.set_exception_handler(lambda _loop, context: leaks.append(context))
    try:
        with monkeypatch.context() as patch:
            fault = PublicationFault("ShowmatchSuspended", "before")
            patch.setattr(showmatch, "append_showmatch_batch", fault)
            result = await start(bundle)
            game = await finish(bundle, result.game_id)
            await asyncio.sleep(0)
            assert game.play_task.result().status is GameStatus.SUSPENDED
            assert game.bid.state.status == "PLAYING" and fault.failures == 1
            assert game.error == "Showmatch suspension unconfirmed"
            assert isinstance(game.failure, OSError) and leaks == []
            with pytest.raises(RefereeError):
                await bundle.arena.create(BOTS, 1, bundle.arena.config.game_cap_usd)
        calls = len(model.requests)
        assert (await session.control(game.game_id, "pause")).status == "paused"
        assert game.bid.state.resume_status == "PLAYING" and game.error is None
        assert bundle.arena.ledger.spent is not None
        assert (await session.control(game.game_id, "stop")).status == "stopped"
        assert len(model.requests) == calls and leaks == []
    finally:
        await bundle.close()
        loop.set_exception_handler(previous)
