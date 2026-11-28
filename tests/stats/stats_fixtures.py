"""真实临时 SQLite、T13 牌组和 T14 六轮座的可手算事件样本。"""

import json
from dataclasses import asdict

from pkddz.core import (
    RANK_SYMBOLS,
    CardId,
    RulesConfig,
    Side,
    card_id_to_rank,
    official_scores,
)
from pkddz.stats.scoreboard import snapshot_game
from pkddz.store import (
    GameCache,
    GameRecord,
    LlmCall,
    append_events,
    append_llm_call,
    create_game,
    list_games,
    read_events,
    read_llm_calls,
    update_game_cache,
)
from pkddz.tournament import create_dealset, dealset_id, rotations

UTC = "2026-11-28T00:00:00Z"
AGENTS = ("a", "b", "c")
WINNERS = (
    (True, True, True, False, False, False),
    (False, False, True, True, False, False),
)


def initialize(connection, *, track="main", count=2):
    dealset = create_dealset("t16-real", count)
    identity = dealset_id(dealset)
    for deal in dealset.deals:
        initialize_deal(connection, track, identity, deal)
    return identity


def initialize_deal(connection, track, identity, deal):
    for rotation in rotations(deal, AGENTS):
        game = GameRecord(
            id=f"{track}-{deal.idx}-{rotation.perm_idx}",
            track_id=track,
            deal_id=f"{identity}:{deal.idx}",
            perm_idx=rotation.perm_idx,
            seat_map=rotation.seat_map,
        )
        create_game(connection, game)
        events = initial_events(game, identity, deal)
        append_events(connection, game.id, events)
        update_game_cache(connection, game.id, GameCache(status="DEALT"))


def initial_events(game, identity, deal):
    created = event(
        game.id,
        0,
        "GameCreated",
        0,
        dict(
            deal_id=game.deal_id,
            dealset_id=identity,
            perm_idx=game.perm_idx,
            seat_map=game.seat_map,
            rules_version="r1",
            rules_config=asdict(RulesConfig()),
            prompt_version="v1",
        ),
    )
    dealt = event(
        game.id,
        1,
        "Dealt",
        0,
        dict(
            hands=(tuple(sorted((*deal.hands[0], *deal.bottom))), *deal.hands[1:]),
            bottom=deal.bottom,
            landlord_seat=0,
        ),
    )
    return [created, dealt]


def event(game, seq, kind, clock, payload):
    raw = dict(
        game_id=game,
        seq=seq,
        type=kind,
        ts=UTC,
        game_clock_ms=clock,
        payload=payload,
    )
    return json.loads(json.dumps(raw))


def turn(game, seq, seat, clock, *, previous=None):
    prev_seat = None
    if previous is not None:
        prev_seat = 0
    return event(
        game,
        seq,
        "TurnStarted",
        clock,
        dict(
            turn_id=seat + 1,
            seat=seat,
            lead=previous is None,
            prev_move=previous,
            prev_seat=prev_seat,
            deadline_ms=120000 + clock,
            budget=dict(time_left_ms=120000, queries_left=16, submits_left=2),
        ),
    )


def finish_all(connection, *, track="main"):
    games = [game for game in list_games(connection) if game.track_id == track]
    for game in games:
        deal_idx = int(game.deal_id.rsplit(":", 1)[1])
        winner = WINNERS[deal_idx % len(WINNERS)][game.perm_idx]
        finish_game(connection, game, landlord_wins=winner)


def finish_game(connection, game, *, landlord_wins, usage=True):
    raw = read_events(connection, game.id)
    events = [turn(game.id, 2, 0, 0)]
    side = Side.FARMERS
    fault_seat = 0
    clock = 30
    if landlord_wins:
        move, played = first_play(game.id, raw[1]["payload"]["hands"][0][0])
        events.extend((played, turn(game.id, 4, 1, 10, previous=move)))
        side, fault_seat = Side.LANDLORD, 1
    payload = dict(
        fault_seat=fault_seat,
        fault_agent=game.seat_map[str(fault_seat)],
        cause="timeout",
        winner_side=side.value,
        scores=list(official_scores(side, 0)),
    )
    events.append(
        event(game.id, len(raw) + len(events), "GameForfeited", clock, payload)
    )
    append_events(connection, game.id, events)
    update_game_cache(
        connection, game.id, GameCache(status="FORFEITED", result=payload)
    )
    if usage:
        append_usage(connection, game, events)


def first_play(game, card):
    rank = card_id_to_rank(CardId(card))
    move = dict(kind="single", main_rank=int(rank), length=1, text=RANK_SYMBOLS[rank])
    played = event(
        game,
        3,
        "ActionPlayed",
        10,
        dict(
            turn_id=1,
            seat=0,
            request_id="first",
            move=move,
            card_ids=[card],
            taunt=None,
            emotion=None,
            reason=None,
        ),
    )
    return move, played


def append_usage(connection, game, events):
    turns = [item for item in events if item["type"] == "TurnStarted"]
    for started in turns:
        payload = started["payload"]
        append_llm_call(connection, call(game, payload["turn_id"], payload["seat"]))


def call(game, turn_id, seat):
    return LlmCall(
        game_id=game.id,
        turn_id=turn_id,
        seat=seat,
        agent_id=game.seat_map[str(seat)],
        request={},
        response={},
        input_tokens=10,
        output_tokens=2,
        cost_usd=0.125,
        latency_ms=7,
        error=None,
        ts=UTC,
    )


def snapshots(connection):
    return [read_snapshot(connection, game) for game in list_games(connection)]


def read_snapshot(connection, game):
    return snapshot_game(
        game, read_events(connection, game.id), read_llm_calls(connection, game.id)
    )
