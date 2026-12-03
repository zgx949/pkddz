"""新typed编译离线例，旧canonical Timeline逐字节不变。"""

import os
from pathlib import Path

import pytest
from tests.server.showmatch.showmatch_support import BOTS, bundle_at, finish, start
from tests.show.showmatch_fixtures import BidTable

from pkddz.server.showmatch.showmatch_history import presentations, read_facts
from pkddz.server.showmatch.showmatch_models import (
    BidOverlayView,
    ShowmatchLive,
    ShowmatchStatus,
)
from pkddz.show import (
    ShowmatchCompileInput,
    compile_showmatch_timeline,
    compile_timeline,
    to_physical_clip,
)
from pkddz.show.showmatch.showmatch_models import (
    BidOverlay,
    BidSegment,
    ShowmatchTimeline,
)


async def test_typed_two_segment_json_and_original_canonical_bytes(
    tmp_path, monkeypatch
):
    bundle, _ = await bundle_at(tmp_path, monkeypatch)
    try:
        result = await start(bundle, players=BOTS)
        game = await finish(bundle, result.game_id)
        facts = read_facts(
            bundle.database.path, bundle.showmatch.session.config, result.game_id
        )
        timeline = await compile_showmatch_timeline(facts, bundle.dependencies.tts)
        assert len(timeline.segments) == 2
        bid, play = timeline.segments
        canonical = await compile_timeline(
            facts.events,
            presentations(bundle.showmatch.session.config, facts.game),
            bundle.dependencies.tts,
        )
        original = canonical.model_dump_json()
        assert play.timeline.model_dump_json() == original
        physical = tuple(
            to_physical_clip(clip, play.engine_to_physical) for clip in canonical.clips
        )
        assert canonical.model_dump_json() == original
        assert play.start_ms == bid.duration_ms
        assert timeline.duration_ms == bid.duration_ms + canonical.duration_ms
        assert (
            ShowmatchTimeline.model_validate_json(timeline.model_dump_json())
            == timeline
        )
        assert any(clip.track == "bid.action" for clip in bid.clips)
        assert game.bid.state.records[-1].typed_payload().show_scores is not None
        save_examples(timeline, physical, original)
    finally:
        await bundle.close()


def save_examples(timeline, physical, canonical):
    target = os.environ.get("S2_EVIDENCE_DIR")
    if target is None:
        return
    directory = Path(target) / "offline-example"
    directory.mkdir(exist_ok=True)
    (directory / "showmatch-timeline.json").write_text(timeline.model_dump_json())
    (directory / "canonical-timeline.json").write_text(canonical)
    payload = "[" + ",".join(clip.model_dump_json() for clip in physical) + "]"
    (directory / "physical-clips.json").write_text(payload)


async def test_bid_only_stop_has_hidden_bottom_and_no_formal_result(tmp_path):
    table = BidTable(tmp_path / "bid.json")
    try:
        table.game.stop(table.stamp())
        compiled = await compile_showmatch_timeline(
            ShowmatchCompileInput(table.owner.journal, None, ()), None
        )
        assert len(compiled.segments) == 1
        overlay = [
            clip.payload
            for clip in compiled.segments[0].clips
            if clip.track == "bid.overlay"
        ][-1]
        assert overlay.bottom_cards is None and overlay.bottom_count == 3
        assert all(count == 17 for count in overlay.cards_left)
        assert "ShowmatchFinished" not in [r.type for r in table.owner.journal.records]
        assert "seed" not in compiled.model_dump_json()
    finally:
        table.close()


def test_typed_timeline_rejects_extra_fields_and_bad_phase():
    with pytest.raises(ValueError):
        ShowmatchTimeline.model_validate(
            {"game_id": "x", "duration_ms": 0, "roster": [], "segments": [], "seed": 1}
        )


@pytest.mark.parametrize("value", [False, True, 0.0, -0.0, 1.0, 1, -1, "0"])
async def test_bid_segment_fixed_zero_is_strict_integer(tmp_path, value):
    table = BidTable(tmp_path / "bid.json")
    try:
        timeline = await compile_showmatch_timeline(
            ShowmatchCompileInput(table.owner.journal, None, ()), None
        )
        payload = timeline.segments[0].model_dump(mode="json")
        original = timeline.segments[0].model_dump_json()
        assert BidSegment.model_validate(payload).model_dump_json() == original
        payload["start_ms"] = value
        with pytest.raises(ValueError):
            BidSegment.model_validate(payload)
    finally:
        table.close()


@pytest.mark.parametrize("model", [BidOverlay, BidOverlayView])
@pytest.mark.parametrize("value", [False, True, 3.0, 0.0, 0, 2, 4, "3"])
async def test_bid_bottom_count_fixed_three_is_strict_integer(tmp_path, model, value):
    table = BidTable(tmp_path / "bid.json")
    try:
        timeline = await compile_showmatch_timeline(
            ShowmatchCompileInput(table.owner.journal, None, ()), None
        )
        overlay = timeline.segments[0].clips[0].payload
        payload = overlay.model_dump(mode="json")
        assert (
            model.model_validate(payload).model_dump_json() == overlay.model_dump_json()
        )
        payload["bottom_count"] = value
        with pytest.raises(ValueError):
            model.model_validate(payload)
    finally:
        table.close()


def test_initialization_cursor_is_required_nullable_without_fabricated_sequence():
    payload = {"game_id": "showmatch-initializing", "status": "error"}
    assert ShowmatchStatus.model_fields["cursor"].is_required()
    assert ShowmatchLive.model_fields["cursor"].is_required()
    with pytest.raises(ValueError):
        ShowmatchStatus.model_validate(payload)
    result = ShowmatchStatus.model_validate({**payload, "cursor": None})
    assert result.model_dump(mode="json")["cursor"] is None
    cursor = {"journal_seq": 7, "engine_seq": 2}
    result = ShowmatchStatus.model_validate({**payload, "cursor": cursor})
    assert result.model_dump(mode="json")["cursor"] == cursor
