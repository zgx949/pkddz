"""show 层canonical clip→独立物理席clip，旧对象和正式scores不修改。"""

from copy import deepcopy
from typing import Literal

from pydantic import TypeAdapter

from pkddz.show.compile._models import Clip
from pkddz.show.showmatch.showmatch_models import Natural, Seats
from pkddz.store import JsonObject, showmatch

_OBJECT = TypeAdapter(JsonObject)


class PlaySource(showmatch.ShowModel):
    """保留旧事件序号，流名明确为play。"""

    stream: Literal["play"] = "play"
    seq: Natural


class ShowmatchPlayClip(showmatch.JsonModel):
    """独立typed物理片段，不写回旧Timeline/StageState。"""

    id: str
    source: PlaySource
    track: str
    start_ms: Natural
    duration_ms: Natural
    payload: showmatch.FrozenJson


def to_physical_clip(clip: Clip, mapping: Seats) -> ShowmatchPlayClip:
    """只转换可见坐标；同一旧对象可以重复映射且字节保持。"""
    if set(mapping) != {0, 1, 2}:
        raise ValueError("映射不是三席双射")
    payload = deepcopy(clip.payload)
    track: str = clip.track
    kind, separator, seat = track.partition(":")
    if separator and kind in ("anim", "audio"):
        track = f"{kind}:{mapping[int(seat)]}"
    if track == "subtitle":
        payload["seat"] = _seat(payload["seat"], mapping)
    if track == "camera":
        _camera(payload, mapping)
    if track == "overlay":
        _overlay(payload, mapping)
    return ShowmatchPlayClip(
        id=clip.id,
        source=PlaySource(seq=clip.event_seq),
        track=track,
        start_ms=clip.start_ms,
        duration_ms=clip.duration_ms,
        payload=showmatch.freeze_json(payload),
    )


def _seat(value: object, mapping: Seats) -> int:
    if type(value) is not int or value not in (0, 1, 2):
        raise ValueError("缺少canonical席")
    return mapping[value]


def _camera(payload: JsonObject, mapping: Seats) -> None:
    preset = payload.get("preset")
    if isinstance(preset, str) and preset.startswith("closeup_"):
        payload["preset"] = f"closeup_{mapping[int(preset.removeprefix('closeup_'))]}"


def _overlay(payload: JsonObject, mapping: Seats) -> None:
    payload["landlord_seat"] = _seat(payload["landlord_seat"], mapping)
    if payload["seat"] is not None:
        payload["seat"] = _seat(payload["seat"], mapping)
    if payload["last_move"] is not None:
        move = _OBJECT.validate_python(payload["last_move"])
        move["seat"] = _seat(move["seat"], mapping)
        payload["last_move"] = move
    payload["hands"] = _dictionary(payload["hands"], mapping)
    payload["cards_left"] = _dictionary(payload["cards_left"], mapping)
    scores = TypeAdapter(tuple[int, int, int]).validate_python(payload["scores"])
    physical = dict(zip(mapping, scores, strict=True))
    payload["scores"] = [physical[index] for index in range(3)]


def _dictionary(value: object, mapping: Seats) -> JsonObject:
    data = _OBJECT.validate_python(value)
    return {str(mapping[int(key)]): item for key, item in data.items()}
