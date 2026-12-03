"""S1 真实公共竞叫边界、36条单副分支及不可变事实重放。"""

import hashlib
import json
from dataclasses import FrozenInstanceError
from itertools import chain

import pytest
from pydantic import ValidationError

from pkddz.engine.bidding import bid_events as ev
from pkddz.engine.bidding.bid_game import BidBoundary, create_bid_record
from pkddz.engine.bidding.bid_reducer import apply_bid, fold_bid
from pkddz.engine.bidding.bid_state import BidState, next_action
from pkddz.store import showmatch
from pkddz.tournament import canonical_bytes, create_dealset, dealset_id

STAMP = ev.Stamp(ts="2026-11-29T00:00:00Z", game_clock_ms=0)
PATHS = [
    ("call no_rob no_rob", 0, 0),
    ("call rob no_rob no_rob", 1, 1),
    ("call rob no_rob rob", 0, 2),
    ("call no_rob rob no_rob", 2, 1),
    ("call no_rob rob rob", 0, 2),
    ("call rob rob no_rob", 2, 2),
    ("call rob rob rob", 0, 3),
    ("no_call call no_rob", 1, 0),
    ("no_call call rob no_rob", 2, 1),
    ("no_call call rob rob", 1, 2),
    ("no_call no_call call", 2, 0),
    ("no_call no_call no_call", None, 0),
]


def header(seed="s1"):
    deals = create_dealset(seed, 3)
    return ev.Header(
        game_id="show1-s1",
        seed_text=seed,
        dealset_id=dealset_id(deals),
        dealset_json=ev.DealSet.model_validate_json(canonical_bytes(deals)),
        first_caller=ev.first_caller(seed),
        roster=tuple(
            ev.RosterSeat(
                physical_seat=seat,
                participant_id=f"actor-{seat}",
                actor_kind="bot",
                provider="local",
                model_id=None,
                display_name=f"选手{seat}",
            )
            for seat in range(3)
        ),
        game_cap_usd="1.00",
        model_config_digest="0" * 64,
    )


def boundary(tmp_path, seed="s1", name="journal"):
    owner = showmatch.create_showmatch_journal(
        tmp_path / name, create_bid_record(header(seed), STAMP)
    )
    game = BidBoundary(owner)
    game.start(STAMP)
    return owner, game


def submit(game, action, *, stamp=STAMP, request_id=None):
    state = game.state
    if request_id is None:
        request_id = f"request-{state.decision_id}"
    return game.submit(
        state.actor_seat,
        {"decision_id": state.decision_id, "request_id": request_id, "action": action},
        stamp,
    )


def actions(game, text):
    for action in text.split():
        assert submit(game, action)["ok"] is True


@pytest.mark.parametrize("seed", ["s6", "s3", "s1"])
@pytest.mark.parametrize(("trace", "offset", "rob_count"), PATHS)
def test_all_36_single_deal_branches(tmp_path, seed, trace, offset, rob_count):
    owner, game = boundary(tmp_path, seed)
    first = game.state.header.first_caller
    actions(game, trace)
    state = game.state
    assert state.decision_id <= 4
    if offset is None:
        assert state.deal_attempt == 1 and state.status == "ACTIVE"
        assert state.actor_seat == (first + 1) % 3
        assert state.landlord_physical_seat is None
    else:
        assert state.status == "LOCKED"
        assert state.landlord_physical_seat == (first + offset) % 3
        assert state.rob_count == rob_count
        assert state.engine_to_physical[0] == state.landlord_physical_seat
    assert fold_bid(showmatch.read_showmatch_journal(owner.path).records) == state
    owner.close()


@pytest.mark.parametrize("last", ["no_call no_call no_call", "call rob rob rob"])
def test_three_deal_bound_and_ten_decisions(tmp_path, last):
    owner, game = boundary(tmp_path)
    actions(game, "no_call no_call no_call no_call no_call no_call " + last)
    state = game.state
    accepted = [
        record for record in state.records if record.type == "BidActionAccepted"
    ]
    assert len(accepted) in (9, 10)
    assert state.deal_attempt == 2
    starts = [
        record.typed_payload()
        for record in state.records
        if record.type == "BidDealStarted"
    ]
    assert len(starts) == 3 and len({deal.deal_id for deal in starts}) == 3
    if last.startswith("no_call"):
        assert state.status == "STOPPED" and state.stop_reason == "all_no_call_limit"
        assert state.landlord_physical_seat is None
    else:
        assert state.status == "LOCKED" and state.rob_count == 3
    assert not any(record.type == "GameForfeited" for record in state.records)
    owner.close()


def test_every_record_preserves_54_and_frozen_values(tmp_path):
    owner, game = boundary(tmp_path)
    actions(game, "no_call no_call no_call call rob rob rob")
    state = None
    for record in game.state.records:
        state = apply_bid(state, record)
        if state.hands is not None:
            assert set((*chain.from_iterable(state.hands), *state.bottom)) == set(
                range(54)
            )
            assert tuple(map(len, state.hands)) == (17, 17, 17)
    state = game.state
    with pytest.raises(FrozenInstanceError):
        state.rob_count = 99
    with pytest.raises(TypeError):
        state.records[0].payload["header"]["seed_text"] = "changed"
    owner.close()


def test_first_caller_matches_domain_hash_and_attempt_rotation(tmp_path):
    owner, game = boundary(tmp_path, "明确UTF8🌊")
    expected = (
        int.from_bytes(
            hashlib.sha256("happy-call-rob/v1\n明确UTF8🌊".encode()).digest()[:8], "big"
        )
        % 3
    )
    assert game.state.actor_seat == expected
    actions(game, "no_call no_call no_call")
    assert game.state.actor_seat == (expected + 1) % 3
    owner.close()


@pytest.mark.parametrize("field", ["idx", "landlord_seat"])
def test_injected_dealset_rejects_bool_and_bad_identity(field):
    raw = json.loads(canonical_bytes(create_dealset("s1", 3)))
    raw["deals"][0][field] = False
    with pytest.raises(ValidationError):
        ev.DealSet.model_validate(raw)


@pytest.mark.parametrize("bad", [True, -1, 54, 1.5])
def test_injected_cards_are_strict_and_conserved(bad):
    raw = json.loads(canonical_bytes(create_dealset("s1", 3)))
    raw["deals"][0]["hands"][0][0] = bad
    with pytest.raises(ValidationError):
        ev.DealSet.model_validate(raw)


def test_header_rejects_hash_roster_seed_and_extra():
    original = header().model_dump(mode="json")
    for change in (
        {"dealset_id": "f" * 64},
        {"seed_text": "other"},
        {"first_caller": True},
        {"max_redeals": 3},
        {"extra": 1},
    ):
        with pytest.raises(ValidationError):
            ev.Header.model_validate(dict(original, **change))


def test_wrong_record_phase_seat_after_and_seq_are_rejected(tmp_path):
    owner, game = boundary(tmp_path)
    actions(game, "call rob rob rob")
    records = list(game.state.records)
    action = next(record for record in records if record.type == "BidActionAccepted")
    before = apply_prefix(records[: action.seq])
    for change in (
        {"physical_seat": (action.typed_payload().physical_seat + 1) % 3},
        {"deal_attempt": 1},
        {"rob_count_after": 3},
        {"action": "no_rob"},
    ):
        raw = action.model_dump(mode="json")
        raw["payload"].update(change)
        with pytest.raises(ValueError):
            apply_bid(before, showmatch.Record.model_validate(raw))
    for change in ({"seq": action.seq + 1}, {"game_id": "wrong"}, {"seq": True}):
        with pytest.raises(ValueError):
            apply_bid(
                before,
                showmatch.Record.model_validate(
                    dict(action.model_dump(mode="json"), **change)
                ),
            )
    owner.close()


def apply_prefix(records):
    state = None
    for record in records:
        state = apply_bid(state, record)
    return state


def test_success_response_and_action_are_an_indivisible_published_batch(tmp_path):
    owner, game = boundary(tmp_path)
    actions(game, "call no_rob no_rob")
    records = game.state.records
    first = next(record for record in records if record.type == "BidActionAccepted")
    with pytest.raises(ValueError, match="同批"):
        fold_bid(records[: first.seq])
    pending = apply_prefix(records[: first.seq])
    wrong = showmatch.Record(
        game_id=pending.header.game_id,
        seq=first.seq,
        ts=STAMP.ts,
        game_clock_ms=0,
        type="ShowmatchStopped",
        payload={"reason": "manual", "fault_physical_seat": None},
    )
    with pytest.raises(ValueError, match="紧邻"):
        apply_bid(pending, wrong)
    owner.close()


def test_no_call_permanently_exits_and_unique_reclaim(tmp_path):
    owner, game = boundary(tmp_path)
    first = game.state.actor_seat
    submit(game, "no_call")
    assert not game.state.eligible[first]
    submit(game, "call")
    assert first not in game.state.rob_queue
    submit(game, "rob")
    assert game.state.phase == "reclaim"
    caller = game.state.actor_seat
    submit(game, "rob")
    assert game.state.status == "LOCKED" and game.state.reclaim_used
    with pytest.raises(ValueError):
        next_action(game.state, caller, "rob")
    owner.close()


@pytest.mark.parametrize(
    "change",
    [
        {"decision_id": True},
        {"rob_count": 4},
        {"actor_seat": -1},
        {"deal_attempt": False},
    ],
)
def test_public_state_input_is_strict(change):
    with pytest.raises(ValidationError):
        BidState(header=header(), **change)


def test_branch_seeds_cover_all_first_callers():
    assert tuple(header(seed).first_caller for seed in ("s6", "s3", "s1")) == (0, 1, 2)


@pytest.mark.parametrize("field", ["ok", "response"])
def test_recorded_tool_cannot_claim_invented_success(tmp_path, field):
    owner, game = boundary(tmp_path)
    raw = {
        "decision_id": 1,
        "physical_seat": game.state.actor_seat,
        "tool": "submit_bid",
        "args": {"decision_id": 1, "request_id": "r", "action": "no_rob"},
        "ok": False,
        "ms": 0,
        "response": {
            "ok": False,
            "decision_id": 1,
            "accepted_action": None,
            "error_code": "ILLEGAL_BID_ACTION",
            "attempts_left": 1,
            "phase_complete": False,
        },
    }
    raw[field] = {"ok": True}
    if field == "ok":
        raw[field] = True
    record = showmatch.Record(
        game_id=game.state.header.game_id,
        seq=len(game.state.records),
        ts=STAMP.ts,
        game_clock_ms=0,
        type="BidToolCalled",
        payload=raw,
    )
    with pytest.raises(ValueError):
        apply_bid(game.state, record)
    owner.close()
