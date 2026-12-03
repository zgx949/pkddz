"""T24 HTTP 边界的可信依赖与覆盖输入；不依赖未合入的 T25。"""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StrictBool, StrictInt

from pkddz.engine import Budget, GameState
from pkddz.server.media_registry import MediaRegistry
from pkddz.store import JsonObject

type ResourceId = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")]
type NonNegative = Annotated[StrictInt, Field(ge=0)]
type Camera = Literal["wide", "top", "closeup_0", "closeup_1", "closeup_2"]


class RefereeError(ValueError):
    """边界领域错误；消息只使用固定文本，不带凭证或磁盘路径。"""

    def __init__(self, status: int, message: str) -> None:
        """保存 HTTP 状态与可以公开的错误原因。"""
        super().__init__(message)
        self.status = status


class OverrideUncertainError(RefereeError):
    """Q021 唯一批准的发布不确定静态响应。"""

    def __init__(self) -> None:
        """不输出异常输入、路径、凭证或未冻结状态字段。"""
        super().__init__(503, "Override publication outcome uncertain")


class _Input(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class _Edit(_Input):
    event_seq: NonNegative


class SetCamera(_Edit):
    """05 set_camera 覆盖。"""

    op: Literal["set_camera"]
    preset: Camera


class SetTaunt(_Edit):
    """05 set_taunt 覆盖，重合成由可信时间轴提供方完成。"""

    op: Literal["set_taunt"]
    text: str


class InsertPause(_Edit):
    """05 insert_pause 覆盖。"""

    op: Literal["insert_pause"]
    after: StrictBool
    duration_ms: NonNegative


class Slowmo(_Edit):
    """05 slowmo 视觉覆盖。"""

    op: Literal["slowmo"]
    rate: Annotated[float, Field(strict=True, gt=0, le=1)]


class SetThink(_Edit):
    """05 set_think_ms 覆盖。"""

    op: Literal["set_think_ms"]
    duration_ms: NonNegative


class AddMarker(_Edit):
    """05 add_marker 覆盖。"""

    op: Literal["add_marker"]
    label: str


type Edit = Annotated[
    SetCamera | SetTaunt | InsertPause | Slowmo | SetThink | AddMarker,
    Field(discriminator="op"),
]


class Overrides(_Input):
    """05 覆盖文件；base_rev 为待替换的已发布时间轴版本。"""

    base_rev: Annotated[StrictInt, Field(ge=1)]
    edits: tuple[Edit, ...]


class TimelineSource(Protocol):
    """可信编译器窄接口；T24 不构造伪时间轴或调用付费音源。"""

    async def read(self, game_id: str, overrides: Overrides | None) -> JsonObject:
        """返回真实最终时间轴；有覆盖时 rev 必须等于 base_rev + 1。

        缺资源/冲突/不可用分别抛 RefereeError(404/409/503)，不修改 events。
        """
        ...


@dataclass(frozen=True)
class RefereeSnapshot:
    """真实预算和已加载选手配置；只接受服务端可信回调提供。"""

    budget: Budget | None
    agents: Mapping[str, JsonValue]
    allow_unknown_budget: bool = False


@dataclass(frozen=True)
class Track:
    """可信赛道目录的公开字段；不直接 dump 含凭证的完整配置。"""

    id: str
    name: str


type Control = Callable[[str, Literal["suspend", "resume"]], Awaitable[GameState]]


@dataclass(frozen=True)
class RefereeResources:
    """T24 组装参数；SQLite 每次在请求线程打开，不共享跨线程连接。"""

    database: Path
    tracks: tuple[Track, ...]
    snapshot: Callable[[GameState], RefereeSnapshot]
    control: Control | None = None
    timeline: TimelineSource | None = None
    agent_journals: Path | None = None


@dataclass(frozen=True)
class LocalResources:
    """可信本机资源目录与音频哈希白名单；不扫描任意路径。"""

    overrides: Path
    audio: Path
    audio_hashes: frozenset[str] = frozenset()
    # 启动配置持有进程内隔离状态；同一资源组重建 app 也不能忘记磁盘写失败。
    uncertain_games: set[str] = field(default_factory=set, repr=False, compare=False)

    media_registry: MediaRegistry | None = None

    def __post_init__(self) -> None:
        """拒绝显式目录不一致与双源白名单漂移，保留旧位置参数。"""
        registry = self.media_registry
        if registry is None:
            return
        if registry.audio_dir != self.audio:
            raise ValueError("Media directory mismatch")
        if not self.audio_hashes.issubset(registry.hashes):
            raise ValueError("Media whitelist mismatch")


@dataclass(frozen=True)
class RefereeAuth:
    """独立裁判 token，由启动边界从已加载 .env 注入；repr 不泄密。"""

    token: str = field(repr=False)
    secrets: tuple[str, ...] = field(default=(), repr=False)

    def __post_init__(self) -> None:
        """空凭证拒绝启动，防止空 Bearer 成为有效身份。"""
        if (
            not self.token
            or not self.token.isascii()
            or any(character.isspace() for character in self.token)
        ):
            raise ValueError("referee token must be nonempty ASCII")
