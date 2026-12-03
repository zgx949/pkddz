"""Deterministic offline samples compiled from actual S1/S2 public models."""

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from pkddz.engine.bidding import bid_events, bid_game, bid_observation
from pkddz.server.showmatch.showmatch_models import ShowmatchLive, ShowmatchStatus
from pkddz.show import ShowmatchCompileInput, compile_showmatch_timeline
from pkddz.show.showmatch.showmatch_bid import overlay
from pkddz.store import showmatch
from pkddz.tournament import canonical_bytes, create_dealset, dealset_id

STAMP = bid_events.Stamp(ts="2026-11-29T00:00:00Z", game_clock_ms=0)


def _header() -> bid_events.Header:
    deals = create_dealset("s3-offline", 3)
    roster = tuple(_seat(index) for index in range(3))
    return bid_events.Header.model_validate(
        {
            "game_id": "showmatch-s3-sample",
            "seed_text": "s3-offline",
            "dealset_id": dealset_id(deals),
            "dealset_json": bid_events.DealSet.model_validate_json(
                canonical_bytes(deals)
            ),
            "first_caller": bid_events.first_caller("s3-offline"),
            "roster": roster,
            "game_cap_usd": "1.00",
            "model_config_digest": "0" * 64,
        }
    )


def _seat(index: int) -> bid_events.RosterSeat:
    providers = ("deepseek", "greedy_bot", "random_bot")
    return bid_events.RosterSeat.model_validate(
        {
            "physical_seat": index,
            "participant_id": f"sample-p{index}",
            "actor_kind": "bot",
            "provider": providers[index],
            "model_id": None,
            "display_name": providers[index],
        }
    )


def _submit(game: bid_game.BidBoundary, action: str) -> None:
    state = game.state
    game.submit(
        state.actor_seat,
        {
            "request_id": f"sample-{len(state.records)}",
            "decision_id": state.decision_id,
            "action": action,
        },
        STAMP,
    )


async def _sample(owner: showmatch.JournalOwner) -> dict[str, object]:
    game = bid_game.BidBoundary(owner)
    game.start(STAMP)
    initial = await _timeline(owner)
    _submit(game, "call")
    _submit(game, "rob")
    _submit(game, "no_rob")
    _submit(game, "rob")
    locked = await _timeline(owner)
    game.prepare_play(STAMP)
    prepared = await _timeline(owner)
    canonical = bid_observation.canonical_play(game.state, STAMP)
    game.attach_play(canonical.game, canonical.events, STAMP)
    facts = ShowmatchCompileInput(owner.journal, canonical.game, canonical.events)
    timeline = await compile_showmatch_timeline(facts, None)
    live = _live(game, timeline.model_dump(mode="json"))
    status = ShowmatchStatus.model_validate(
        live.model_dump(mode="json"), extra="ignore"
    )
    return {
        "initial": initial,
        "locked": locked,
        "prepared": prepared,
        "timeline": timeline.model_dump(mode="json"),
        "live": live.model_dump(mode="json"),
        "status": status.model_dump(mode="json"),
        "service": {"enabled": True, "active": status.model_dump(mode="json")},
        "empty_service": {"enabled": True, "active": None},
    }


async def _timeline(owner: showmatch.JournalOwner) -> dict[str, object]:
    timeline = await compile_showmatch_timeline(
        ShowmatchCompileInput(owner.journal, None, ()), None
    )
    return timeline.model_dump(mode="json")


def _live(game: bid_game.BidBoundary, timeline: object) -> ShowmatchLive:
    state = game.state
    return ShowmatchLive.model_validate(
        {
            "game_id": state.header.game_id,
            "status": "running",
            "phase": "play",
            "cursor": {"journal_seq": state.records[-1].seq, "engine_seq": 1},
            "roster": state.header.roster,
            "landlord_physical_seat": state.landlord_physical_seat,
            "engine_to_physical": state.engine_to_physical,
            "bid_view": overlay(state).model_dump(mode="json"),
            "play_view": None,
            "timeline": timeline,
            "calls": 0,
            "cost_usd": "0",
            "reserved_usd": "0",
            "game_cap_usd": "1",
            "total_cap_usd": "10",
            "spent_usd": "0",
            "spending_blocked": False,
            "thinking_physical_seat": None,
            "error": None,
        }
    )


def showmatch_samples() -> dict[str, object]:
    """Use a private temporary journal; no SDK, paid TTS, network or archive IO."""
    with TemporaryDirectory(prefix="pkddz-s3-contract-") as directory:
        owner = showmatch.create_showmatch_journal(
            Path(directory).resolve() / "bid.json",
            bid_game.create_bid_record(_header(), STAMP),
        )
        try:
            samples = asyncio.run(_sample(owner))
            samples["stopped"] = _stopped(Path(directory).resolve())
            return samples
        finally:
            owner.close()


def _stopped(directory: Path) -> dict[str, object]:
    owner = showmatch.create_showmatch_journal(
        directory / "stopped.json", bid_game.create_bid_record(_header(), STAMP)
    )
    try:
        game = bid_game.BidBoundary(owner)
        game.start(STAMP)
        for _index in range(9):
            _submit(game, "no_call")
        return asyncio.run(_timeline(owner))
    finally:
        owner.close()
