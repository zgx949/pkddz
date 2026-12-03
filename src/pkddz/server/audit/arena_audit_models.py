"""仅本机审计接口使用的响应模型，不扩展冻结 wire。"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from pkddz.store import JsonObject

type Natural = Annotated[int, Field(ge=0)]


class AuditGame(BaseModel):
    """对局最小公开汇总，不含 Header、seed 或凭据资源。"""

    model_config = ConfigDict(extra="forbid")
    game_id: str
    track_id: str
    status: str
    started_at: str | None
    finished_at: str | None
    call_count: Natural
    error_count: Natural
    models: list[str]


class AuditGames(BaseModel):
    """有界近期对局封套。"""

    model_config = ConfigDict(extra="forbid")
    games: list[AuditGame]


class AuditCalls(BaseModel):
    """原裁判日志逐字段条目不变，只验证同形分页封套。"""

    model_config = ConfigDict(extra="forbid")
    items: list[JsonObject]
    next_after_id: Natural
    has_more: bool
