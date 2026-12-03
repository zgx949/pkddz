"""Q020 导演上行消息的严格判别联合；event 只来自真实 engine Event。"""

import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, TypeAdapter

from pkddz.server.director.referee_models import Camera

type Revision = Annotated[StrictInt, Field(ge=1)]
type Milliseconds = Annotated[StrictInt, Field(ge=0)]
type GameId = Annotated[str, Field(min_length=1)]


class _Message(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class Playhead(_Message):
    """导演唯一时钟的播放位置；拒绝额外字段、bool 整数与非有限倍速。"""

    type: Literal["playhead"]
    game_id: GameId
    timeline_rev: Revision
    playing: StrictBool
    t_ms: Milliseconds
    rate: Annotated[float, Field(strict=True, ge=0.5, le=8)]
    sent_at: Milliseconds


class CameraOverride(_Message):
    """手动镜头或 null 清除覆盖。"""

    type: Literal["camera_override"]
    camera: Camera | None


class Load(_Message):
    """舞台加载已发布的真实局/版本。"""

    type: Literal["load"]
    game_id: GameId
    timeline_rev: Revision


type DirectorMessage = Annotated[
    Playhead | CameraOverride | Load, Field(discriminator="type")
]
DIRECTOR_MESSAGE = TypeAdapter(DirectorMessage)


def decode_message(raw: str) -> object:
    """先验证 JSON 语法与重复键，Schema 错误留给调用方映射为 1008。"""
    return json.loads(
        raw, object_pairs_hook=_unique_object, parse_constant=_invalid_constant
    )


def _invalid_constant(value: str) -> object:
    del value
    raise ValueError("Invalid JSON constant")


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result
