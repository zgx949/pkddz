"""真实BidBoundary/BaseAgent/DeepSeek SDK/原GameEngine/RuntimeController整局。"""

import json

import pytest
from tests.server.showmatch_sdk_support import ScriptedSDK
from tests.server.showmatch_support import bundle_at, finish, start

from pkddz.agents import BaseAgent
from pkddz.engine import GameStatus, bid_events, bid_reducer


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
    assert all(provider.http.client.is_closed for provider in model.providers)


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
