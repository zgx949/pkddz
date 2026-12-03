"""S1 本人观测 spy、观众 UI 底牌悬念和规范桥只读一致性。"""

import json
from dataclasses import replace

import pytest
from test_bidding_game import context, locked, persist_play, read_play
from test_bidding_state import STAMP, actions, boundary, header

from pkddz.engine import GameEngine, GameStatus
from pkddz.engine.bidding import bid_events as ev
from pkddz.engine.bidding.bid_game import BidBatch, BidBoundary, create_bid_record
from pkddz.engine.bidding.bid_observation import (
    bid_observation,
    canonical_play,
    spectator_view,
    verify_play,
)
from pkddz.engine.bidding.bid_reducer import apply_bid, fold_bid
from pkddz.store import LlmCall, open_database, read_game, showmatch
from pkddz.store.audit import showmatch_audit


class Spy:
    """仅接收生产 BidObservation 的本地模型输入见证。"""

    def __init__(self):
        """保留实际序列化输入。"""
        self.messages = []

    def observe(self, observation):
        """模拟调用方把同一字段投影送入 messages/tools/history。"""
        value = observation.model_dump(mode="json")
        self.messages.append(
            {
                "observation": value,
                "tools": ["submit_bid"],
                "history": value["bid_history"],
            }
        )
        return json.dumps(self.messages, ensure_ascii=False)


@pytest.mark.parametrize("seat", [0, 1, 2])
def test_spy_only_receives_own_17_and_public_history(tmp_path, seat):
    owner, game = boundary(tmp_path, "private-seed-do-not-disclose")
    spy = Spy()
    observation = bid_observation(game.state, seat, STAMP)
    text = spy.observe(observation)
    assert len(observation.my_hand) == 17 and observation.bottom_cards is None
    assert "private-seed" not in text and game.state.header.dealset_id not in text
    assert "seed" not in text and "dealset" not in text and "hands" not in text
    assert_observation_fields(observation)
    hands = list(game.state.hands)
    other = (seat + 1) % 3
    hands[other] = tuple(reversed(hands[other]))
    changed = replace(
        game.state, hands=tuple(hands), bottom=tuple(reversed(game.state.bottom))
    )
    assert bid_observation(changed, seat, STAMP) == observation
    with pytest.raises(TypeError):
        observation.cards_left["0"] = 99
    if seat != game.state.actor_seat:
        assert observation.legal_actions == () and not observation.is_my_turn
    owner.close()


def test_spectator_three_visible_hands_bottom_null_then_revealed(tmp_path):
    owner, game = boundary(tmp_path)
    view = showmatch.thaw_json(spectator_view(game.state))
    assert list(map(len, view["hands"])) == [17, 17, 17]
    assert view["bottom_cards"] is None
    actions(game, "call rob no_rob no_rob")
    revealed = showmatch.thaw_json(spectator_view(game.state))
    assert len(revealed["bottom_cards"]) == 3
    assert sum(revealed["cards_left"]) == 51
    with pytest.raises(ValueError):
        bid_observation(game.state, 0, STAMP)
    owner.close()


def test_public_history_excludes_private_tool_query_and_errors(tmp_path):
    owner, game = boundary(tmp_path)
    first = game.state.actor_seat
    game.query(first, "get_bid_observation", STAMP)
    game.submit(
        first, {"decision_id": 1, "request_id": "bad", "action": "no_rob"}, STAMP
    )
    game.submit(
        first, {"decision_id": 1, "request_id": "good", "action": "call"}, STAMP
    )
    observation = bid_observation(game.state, first, STAMP)
    assert len(observation.bid_history) == 1
    item = observation.bid_history[0].model_dump(mode="json")
    assert item == {
        "decision_id": 1,
        "deal_attempt": 0,
        "physical_seat": first,
        "action": "call",
    }
    assert "request_id" not in observation.model_dump_json()
    owner.close()


@pytest.mark.parametrize("field", ["canonical_digest", "engine_seat_map", "deal_id"])
def test_prepared_payload_must_match_actual_canonical_facts(tmp_path, field):
    owner, game = locked(tmp_path)
    state = game.state
    facts = canonical_play(state, STAMP)
    payload = {
        "canonical_digest": facts.canonical_digest,
        "deal_id": facts.game.deal_id,
        "engine_seat_map": facts.game.seat_map,
        "engine_to_physical": list(state.engine_to_physical),
    }
    changes = {
        "canonical_digest": "f" * 64,
        "engine_seat_map": {"0": "x", "1": "y", "2": "z"},
        "deal_id": "wrong",
    }
    payload[field] = changes[field]
    with pytest.raises(ValueError):
        BidBatch(state, STAMP).add("PlayPrepared", payload)
    owner.close()


def test_readonly_verification_detects_db_seat_cards_and_result_claims(tmp_path):
    owner, game = locked(tmp_path)
    game.prepare_play(STAMP)
    facts = canonical_play(game.state, STAMP)
    connection = open_database(tmp_path / "play.sqlite")
    persist_play(connection, facts)
    actual_game, events = read_game(connection, facts.game.id), read_play(connection)
    with pytest.raises(ValueError):
        verify_play(
            game.state,
            actual_game.model_copy(update={"seat_map": {"0": "x", "1": "y", "2": "z"}}),
            events,
        )
    with pytest.raises(ValueError):
        verify_play(game.state, actual_game, events[:1])
    assert verify_play(game.state, actual_game, events) == "bridge_unconfirmed"
    before = owner.path.read_bytes()
    restart = fold_bid(showmatch.read_showmatch_journal(owner.path).records)
    assert verify_play(restart, actual_game, events) == "bridge_unconfirmed"
    assert owner.path.read_bytes() == before
    connection.close()
    owner.close()


def test_audit_ownership_and_late_attempts_cannot_invent_decisions(tmp_path):
    owner, game = boundary(tmp_path)
    payload = {
        "decision_id": 999,
        "physical_seat": 0,
        "seat_space": "physical",
        "call": LlmCall(
            game_id=game.state.header.game_id,
            turn_id=999,
            seat=0,
            agent_id="actor-0",
            request={},
            response={},
            input_tokens=0,
            output_tokens=0,
            cost_usd=0.0,
            latency_ms=0,
            error=None,
            ts=STAMP.ts,
        ).model_dump(mode="json"),
    }
    raw = ev.BidRecord(
        game_id=game.state.header.game_id,
        seq=len(game.state.records),
        ts=STAMP.ts,
        game_clock_ms=0,
        type="BidCallAudited",
        payload=payload,
    )
    with pytest.raises(ValueError):
        apply_bid(game.state, raw)
    owner.close()


def assert_observation_fields(observation):
    assert set(observation.model_dump()) == {
        "game_id",
        "mode_id",
        "seat_space",
        "turn_id",
        "phase",
        "my_seat",
        "my_role",
        "my_hand",
        "bottom_cards",
        "bottom_count",
        "cards_left",
        "deal_attempt",
        "first_actor",
        "actor_seat",
        "candidate_seat",
        "caller_seat",
        "rob_count",
        "legal_actions",
        "is_my_turn",
        "bid_history",
        "budget",
    }


def model_boundary(tmp_path):
    raw = header().model_dump(mode="json")
    actor = raw["first_caller"]
    raw["roster"][actor].update(
        actor_kind="model", provider="deepseek", model_id="offline-model"
    )
    owner = showmatch.create_showmatch_journal(
        tmp_path / "model-journal",
        create_bid_record(ev.Header.model_validate(raw), STAMP),
    )
    game = BidBoundary(owner)
    game.start(STAMP)
    return owner, game, actor


def start_request(owner, game, actor, attempt):
    batch = BidBatch(game.state, STAMP)
    batch.add(
        "BidRequestStarted",
        {
            "decision_id": 1,
            "physical_seat": actor,
            "request_id": "model-request",
            "attempt_id": attempt,
            "model_id": "offline-model",
            "reservation_key": attempt,
        },
    )
    showmatch.append_showmatch_batch(
        owner, len(owner.journal.records) - 1, batch.records
    )


def model_call(actor, attempt="attempt-1"):
    return LlmCall(
        game_id="show1-s1",
        turn_id=1,
        seat=actor,
        agent_id=f"actor-{actor}",
        request={
            "request_id": "model-request",
            "attempt_id": attempt,
            "model_id": "offline-model",
            "params": {},
            "messages": [{"content": "offline"}],
            "tools": [],
        },
        response={
            "text": "",
            "tool_calls": [],
            "usage": {"input_tokens": 1, "output_tokens": 2},
            "accounting": {
                "complete": True,
                "exact_cost_usd": "0.000001",
                "usd_per_million": {
                    "input": "0.2",
                    "output": "0.4",
                    "cached_input": "0",
                },
            },
        },
        input_tokens=1,
        output_tokens=2,
        cost_usd=0.000001,
        latency_ms=3,
        error=None,
        ts=STAMP.ts,
    )


def test_actual_reserved_hook_audit_pause_and_late_response(tmp_path):
    owner, game, actor = model_boundary(tmp_path)
    start_request(owner, game, actor, "attempt-1")
    with pytest.raises(ValueError):
        start_request(owner, game, actor, "attempt-1")
    sink = showmatch_audit.ShowmatchAuditSink(owner, lambda: 0)
    assert sink.append_call(model_call(actor)) == 4
    assert game.state.decision_id == 1 and game.state.status == "ACTIVE"
    start_request(owner, game, actor, "attempt-2")
    game.suspend(STAMP)
    sink.append_call(model_call(actor, "attempt-2"))
    assert game.state.status == "SUSPENDED"
    before = len(game.state.records)
    assert (
        game.submit(
            actor, {"decision_id": 1, "request_id": "late", "action": "call"}, STAMP
        )["error_code"]
        == "REVIEW_REQUIRED"
    )
    assert len(game.state.records) == before
    game.stop(STAMP)
    assert game.state.status == "STOPPED" and len(sink.read_calls("show1-s1")) == 2
    owner.close()


def test_unreserved_or_cross_model_request_rejected(tmp_path):
    owner, game, actor = model_boundary(tmp_path)
    payload = {
        "decision_id": 1,
        "physical_seat": actor,
        "request_id": "r",
        "attempt_id": "a",
        "reservation_key": "a",
        "model_id": "other",
    }
    with pytest.raises(ValueError):
        BidBatch(game.state, STAMP).add("BidRequestStarted", payload)
    call = model_call(actor)
    raw = showmatch.Record(
        game_id="show1-s1",
        seq=len(game.state.records),
        ts=STAMP.ts,
        game_clock_ms=0,
        type="BidCallAudited",
        payload={
            "decision_id": 1,
            "physical_seat": actor,
            "seat_space": "physical",
            "call": call.model_dump(mode="json"),
        },
    )
    with pytest.raises(ValueError, match="预留"):
        apply_bid(game.state, raw)
    owner.close()


async def test_playing_pause_resume_stop_preserves_real_canonical_facts(tmp_path):
    owner, game = locked(tmp_path)
    game.prepare_play(STAMP)
    facts = canonical_play(game.state, STAMP)
    connection = open_database(tmp_path / "play.sqlite")
    persist_play(connection, facts)
    game.attach_play(read_game(connection, facts.game.id), read_play(connection), STAMP)
    engine = GameEngine(connection, facts.game.id, context)
    await engine.start()
    await engine.suspend(1, "manual", "offline control test")
    game.suspend(STAMP)
    assert game.state.resume_status == "PLAYING"
    assert (
        verify_play(
            game.state, read_game(connection, facts.game.id), read_play(connection)
        )
        == "attached"
    )
    game.resume(STAMP)
    await engine.resume(1)
    assert game.state.status == "PLAYING" and engine.state.status == GameStatus.PLAYING
    await engine.suspend(1, "manual", "offline stop")
    game.stop(STAMP)
    assert engine.state.status == GameStatus.SUSPENDED and engine.state.result is None
    assert game.state.status == "STOPPED"
    assert not any(event.type == "GameForfeited" for event in read_play(connection))
    connection.close()
    owner.close()


@pytest.mark.parametrize("conflict", [False, True])
def test_started_has_only_one_audited_completion_on_disk(tmp_path, conflict):
    owner, game, actor = model_boundary(tmp_path)
    start_request(owner, game, actor, "attempt-1")
    sink = showmatch_audit.ShowmatchAuditSink(owner, lambda: 0)
    sink.append_call(model_call(actor))
    raw = owner.journal.records[-1].model_dump(mode="json")
    raw["seq"] += 1
    if conflict:
        raw["payload"]["call"]["response"]["text"] = "different completion"
    showmatch.append_showmatch_batch(
        owner, raw["seq"] - 1, (showmatch.Record.model_validate(raw),)
    )
    before = owner.path.read_bytes()
    owner.close()
    with pytest.raises(ValueError, match="已完成"):
        fold_bid(showmatch.read_showmatch_journal(owner.path).records)
    assert owner.path.read_bytes() == before
