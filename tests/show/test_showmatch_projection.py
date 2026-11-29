"""物理投影覆盖全部坐标位置，不回写旧canonical对象或正式分。"""

import pytest
from tests.show.timeline_fixtures import FakeProvider, game, seats

from pkddz.show import compile_timeline, to_physical_clip
from pkddz.store import showmatch


@pytest.mark.parametrize("mapping", [(0, 1, 2), (1, 2, 0), (2, 0, 1)])
async def test_projection_remaps_tracks_and_overlay_without_mutation(mapping):
    canonical = await compile_timeline(game(), seats(), FakeProvider([]))
    before = canonical.model_dump_json()
    clips = tuple(to_physical_clip(clip, mapping) for clip in canonical.clips)
    assert canonical.model_dump_json() == before
    for source, physical in zip(canonical.clips, clips, strict=True):
        assert (
            physical.source.stream == "play" and physical.source.seq == source.event_seq
        )
        assert (physical.id, physical.start_ms, physical.duration_ms) == (
            source.id,
            source.start_ms,
            source.duration_ms,
        )
        check_payload(source, physical, mapping)
    assert [clip.payload["scores"] for clip in clips if clip.track == "overlay"][
        -1
    ] == tuple(dict(zip(mapping, (-2, 1, 1), strict=True))[seat] for seat in range(3))


def check_payload(source, physical, mapping):
    payload = showmatch.thaw_json(physical.payload)
    if source.track.startswith(("anim:", "audio:")):
        kind, seat = source.track.split(":")
        assert physical.track == f"{kind}:{mapping[int(seat)]}"
    if source.track == "subtitle":
        assert payload["seat"] == mapping[source.payload["seat"]]
    if source.track == "camera" and source.payload["preset"].startswith("closeup_"):
        seat = int(source.payload["preset"].split("_")[-1])
        assert payload["preset"] == f"closeup_{mapping[seat]}"
    if source.track == "overlay":
        assert payload["landlord_seat"] == mapping[0]
        assert payload["hands"] == {
            str(mapping[int(key)]): value
            for key, value in source.payload["hands"].items()
        }
        assert payload["cards_left"] == {
            str(mapping[int(key)]): value
            for key, value in source.payload["cards_left"].items()
        }
        if source.payload["last_move"] is not None:
            assert (
                payload["last_move"]["seat"]
                == mapping[source.payload["last_move"]["seat"]]
            )
        if source.payload["seat"] is not None:
            assert payload["seat"] == mapping[source.payload["seat"]]
