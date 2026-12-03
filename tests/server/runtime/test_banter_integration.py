import json

import httpx2
import pytest
from tests.server.arena_support import arena_bundle, client
from tests.server.roles.test_persona_drama import (
    DramaticArena,
    DramaticShowmatch,
    _observation,
)
from tests.server.showmatch.showmatch_support import BOTS, bundle_at, finish, start

from pkddz.agents.performance import personas
from pkddz.core import RANK_SYMBOLS, CardId, card_id_to_rank
from pkddz.engine import ActionPlayed, Dealt
from pkddz.engine.bidding import bid_events


def _public_response(request, response):
    body = json.loads(request.content)
    observation = _observation(body["messages"])
    if observation.get("seat_space") == "physical":
        return response
    document = response.json()
    function = document["choices"][0]["message"]["tool_calls"][0]["function"]
    args = json.loads(function["arguments"])
    args["taunt"] = f"PUBLIC-{observation['my_seat']}-{observation['turn_id']}"
    function["arguments"] = json.dumps(args)
    return httpx2.Response(200, request=request, json=document)


class BanterArena(DramaticArena):
    """Public and private unique probes through real offline SDK calls."""

    async def handle(self, request):
        """Actual submissions carry different public speech and private reasons."""
        return _public_response(request, await super().handle(request))


class BanterShowmatch(DramaticShowmatch):
    """Physical-seat bidding and engine-seat play share only public probes."""

    async def handle(self, request):
        """Keep frozen bidding unchanged and annotate real accepted play."""
        return _public_response(request, await super().handle(request))


def _latest_taunts(body):
    contexts = [
        item["content"]
        for item in body["messages"]
        if '\n{"recent_taunts":' in str(item.get("content"))
    ]
    assert len(contexts) == 1
    return json.loads(contexts[-1].partition("\n")[2])["recent_taunts"]


def _hand_text(cards):
    return "".join(
        RANK_SYMBOLS[card_id_to_rank(CardId(card))] for card in sorted(cards)
    )


def _assert_play_requests(requests, events, mapping=(0, 1, 2)):
    hands = next(event.payload.hands for event in events if isinstance(event, Dealt))
    previous = False
    for request in requests:
        body = json.loads(request.content)
        observation = _observation(body["messages"])
        if observation.get("seat_space") == "physical":
            continue
        recent = _latest_taunts(body)
        accepted = _accepted_before(events, observation["turn_id"])
        _assert_public_subset(recent, accepted[-4:], mapping)
        _assert_private_hands(body, observation["my_seat"], hands)
        if accepted:
            assert recent[-1]["text"] == accepted[-1].payload.taunt
            previous = True
    assert previous


def _accepted_before(events, turn_id):
    return [
        event
        for event in events
        if isinstance(event, ActionPlayed)
        and event.payload.turn_id < turn_id
        and event.payload.taunt
    ]


def _assert_public_subset(recent, accepted, mapping):
    assert len(recent) <= 4
    public = [item for item in recent if item["text"]]
    assert len(public) == len(accepted)
    for item, event in zip(public, accepted, strict=True):
        physical = mapping[int(event.payload.seat)]
        assert item["physical_seat"] == physical
        assert item["persona_name"] == personas.PERSONAS[physical].name
        assert item["text"] == event.payload.taunt
        assert set(item) == {"physical_seat", "persona_name", "action", "text"}
    assert "OS-PRIVATE-SEAT" not in str(recent)


def _assert_private_hands(body, seat, hands):
    text = json.dumps(body, ensure_ascii=False)
    for other in set(range(3)) - {seat}:
        assert _hand_text(hands[other]) not in text
        assert f"OS-PRIVATE-SEAT-{other}" not in text


async def test_classic_banter_reaches_every_next_decision_offline(
    tmp_path, monkeypatch
):
    model = BanterArena()
    bundle, _ = await arena_bundle(tmp_path, monkeypatch, fake=model)
    try:
        async with client(bundle) as http:
            result = await http.post(
                "/api/arena/games", json={"players": ["deepseek"] * 3}
            )
            game_id = result.json()["active_game_id"]
            await bundle.arena.games[game_id].task
        events = bundle.registry.game(game_id).engine.state.events
        _assert_play_requests(model.requests, events)
    finally:
        await bundle.close()


@pytest.mark.parametrize("players", [("deepseek",) * 3, ("deepseek", *BOTS[1:])])
async def test_showmatch_bid_to_play_and_mixed_bots(tmp_path, monkeypatch, players):
    model = BanterShowmatch(landlord=2)
    bundle, _ = await bundle_at(tmp_path, monkeypatch, model=model)
    try:
        created = await start(bundle, players=players)
        game = await finish(bundle, created.game_id)
        events = bundle.registry.game(created.game_id).engine.state.events
        mapping = game.bid.state.engine_to_physical
        assert mapping[0] == 2
        _assert_play_requests(model.requests, events, mapping)
        _assert_bid_requests(model.requests, game)
        if players[1] != "deepseek":
            _assert_bot_taunts(events, mapping)
    finally:
        await bundle.close()


def _assert_bid_requests(requests, game):
    actions = [
        record.typed_payload()
        for record in game.bid.state.records
        if record.type == "BidActionAccepted"
    ]
    for request in requests:
        _assert_bid_request(request, game, actions)


def _assert_bid_request(request, game, actions):
    body = json.loads(request.content)
    observation = _observation(body["messages"])
    if observation.get("seat_space") != "physical":
        return
    recent = _latest_taunts(body)
    expected = [item for item in actions if item.decision_id < observation["turn_id"]]
    assert len(recent) == min(len(expected), 4)
    assert all(item["text"] == "" for item in recent)
    assert [item["physical_seat"] for item in recent] == [
        item.physical_seat for item in expected[-4:]
    ]
    deal = game.bid.state.header.dealset_json.deals[observation["deal_attempt"]]
    _assert_private_hands(body, observation["my_seat"], deal.hands)
    assert all(isinstance(item, bid_events.ActionAccepted) for item in expected)


def _assert_bot_taunts(events, mapping):
    bot_events = [
        event
        for event in events
        if isinstance(event, ActionPlayed) and mapping[int(event.payload.seat)] != 0
    ]
    assert bot_events and all(event.payload.taunt for event in bot_events)
    assert any("号席" in event.payload.taunt for event in bot_events)
