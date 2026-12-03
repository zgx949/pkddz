"""显式 Arena 可信配置与单变量凭证输入；普通 serve 不读取任何模型环境。"""

import asyncio
import importlib
import os
import stat
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Literal, Protocol, Self, cast

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    ValidationInfo,
    field_validator,
    model_validator,
)

from pkddz.agents import (
    BaseAgent,
    DriverPolicy,
    PlayerBoundary,
    TurnOutcome,
    TurnRuntime,
)
from pkddz.core import RulesConfig
from pkddz.engine import Dealt, GameCreated, GameState, Seat
from pkddz.server.director.referee_models import Overrides, RefereeError
from pkddz.server.providers.gateway_config import GatewayConfig
from pkddz.server.runtime.runtime_registry import GameRuntime, RuntimeRegistry
from pkddz.server.show_source import ShowTimelineSource
from pkddz.store import JsonObject
from pkddz.tournament import Deal
from pkddz.tts import (
    SpeechAudio,
    SpeechRequest,
    TTSProvider,
    speech_fingerprint,
    supports_expression,
    synthesize_speech,
)

if TYPE_CHECKING:
    from pkddz.server.budget.arena_cost import ArenaLedger

type SeatKind = Literal[
    "deepseek", "openai", "claude", "gemini", "greedy_bot", "random_bot"
]
type Players = tuple[SeatKind, SeatKind, SeatKind]
SPEECH_CACHE_SIZE = 512
type Money = Annotated[Decimal, Field(gt=0, allow_inf_nan=False)]

GAME_LIMIT = Decimal("0.50")
TOTAL_LIMIT = Decimal("2.00")
DEFAULT_PLAYERS: Players = ("deepseek", "greedy_bot", "greedy_bot")
_QUOTE_PAIR_LENGTH = 2
_START_TIMEOUT_S = 5.0


@dataclass
class _Game:
    # 进度只属于 Arena owner；事实始终来自 registry 中原 engine。
    players: Players
    task: asyncio.Task[GameState]
    stopped: bool = False
    error: str | None = None
    live_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    started: asyncio.Event = field(default_factory=asyncio.Event)
    turn_id: int | None = None

    async def wait_startup(self, readiness: Awaitable[object]) -> None:
        """有界等待控制响应或 ready/done；超时不取消驱动或释放准入。"""
        try:
            async with asyncio.timeout(_START_TIMEOUT_S):
                await readiness
        except TimeoutError:
            self.error = "Arena execution paused; explicit control required"
            raise RefereeError(503, "Arena startup unavailable") from None


class ArenaConfig(BaseModel):
    """仅显式开启后生效；费率为最高费率，未知模型须同时显式核准资源。"""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)
    enabled: StrictBool = True
    personas_enabled: StrictBool = True
    budget_limit_enabled: StrictBool = True
    deal_animation_ms: Annotated[StrictInt, Field(ge=0, le=5000)] = 0
    env_file: Path | None = None
    gateway: GatewayConfig | None = None
    api_key_env: Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9_]*$")] = (
        "DEEPSEEK_API_KEY"
    )
    model_id: Annotated[str, Field(min_length=1)] = "deepseek-flash"
    max_tokens: Annotated[StrictInt, Field(gt=0)] = 2048
    context_tokens: Annotated[StrictInt, Field(gt=0)] = 1_000_000
    input_price_per_m_usd: Money = Decimal("0.30")
    output_price_per_m_usd: Money = Decimal("1.20")
    game_cap_usd: Money = GAME_LIMIT
    total_cap_usd: Money = TOTAL_LIMIT
    ledger_path: Path

    @field_validator("env_file", "ledger_path")
    @classmethod
    def relative(cls, value: Path | None, info: ValidationInfo) -> Path | None:
        """相对路径仅依显式清单基目录解释，不搜索 cwd 或主仓库。"""
        if value is None or value.is_absolute():
            return value
        if not isinstance(info.context, dict):
            raise ValueError("Arena manifest path context required")
        base = info.context.get("base")
        if not isinstance(base, Path):
            raise ValueError("Arena manifest path context required")
        return base / value

    @model_validator(mode="after")
    def limits(self) -> Self:
        """客户端及可信清单均不能抬高本次授权的单局/全测试封顶。"""
        if not self.game_cap_usd <= self.total_cap_usd <= Decimal("10000"):
            raise ValueError("Invalid Arena total cap")
        if self.game_cap_usd > Decimal("1000") or self.max_tokens > self.context_tokens:
            raise ValueError("Invalid Arena game resources")
        if not self.model_id.strip():
            raise ValueError("Explicit Arena model required")
        return self

    @model_validator(mode="before")
    @classmethod
    def explicit_model_resources(cls, value: object) -> object:
        """覆盖型号必须同时显式声明已核准上界，避免沿用另一型号价格。"""
        if (
            isinstance(value, dict)
            and value.get("model_id", "deepseek-flash") != "deepseek-flash"
        ):
            required = {
                "context_tokens",
                "input_price_per_m_usd",
                "output_price_per_m_usd",
            }
            if not required <= value.keys():
                raise ValueError("Explicit verified model resources required")
        return value


class ArenaProviders(Protocol):
    """可信装配得到的同席 BaseAgent 工厂及自有网络资源生命周期。"""

    def configure(self, game_id: str, players: Players) -> None:
        """在 launch 前固定新局三席，不允许中途替换。"""
        ...

    def agent(
        self, runtime: GameRuntime, seat: Seat, boundary: PlayerBoundary
    ) -> BaseAgent:
        """与原 runtime 同库、同席、同窄桥绑定。"""
        ...

    async def aclose(self) -> None:
        """controller 确认结束后才关闭本工厂拥有的 SDK。"""
        ...


def regular_file(path: Path, flags: int) -> int:
    """NOFOLLOW 打开常规单链接文件；错误不包含文件内容。"""
    descriptor = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    metadata = os.fstat(descriptor)
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
        os.close(descriptor)
        raise ValueError("Arena requires a regular single-link file")
    return descriptor


class CredentialConfig(Protocol):
    """Only the selected variable and optional private file are needed."""

    @property
    def env_file(self) -> Path | None:
        """Return the explicit private credential file, if selected."""
        ...

    @property
    def api_key_env(self) -> str:
        """Return the single credential variable name."""
        ...


def read_credential(config: CredentialConfig) -> str | None:
    """只取指定变量；env_file 缺失不回落 ambient，绝不执行 dotenv 内容。"""
    if config.env_file is None:
        return _ambient_credential(config.api_key_env)
    try:
        descriptor = regular_file(config.env_file, os.O_RDONLY)
    except FileNotFoundError:
        return None
    with os.fdopen(descriptor, encoding="utf-8") as source:
        if os.fstat(source.fileno()).st_mode & 0o077:
            raise ValueError("Arena credential file permissions must be private")
        values = [_credential_line(line, config.api_key_env) for line in source]
    selected = [value for value in values if value is not None]
    if len(selected) > 1:
        raise ValueError("Duplicate Arena credential")
    if not selected or not selected[0].strip():
        return None
    # SDKConfig 既有契约只读这一个环境变量；仅显式 Arena 组装才发布所选值。
    os.environ[config.api_key_env] = selected[0]
    return selected[0]


def _ambient_credential(name: str) -> str | None:
    value = os.environ.get(name)
    if not value:
        return None
    return _credential_line(name + "=" + value, name)


def _credential_line(line: str, name: str) -> str | None:
    key, separator, value = line.strip().partition("=")
    if not separator or key.strip() != name:
        return None
    value = value.strip()
    if (
        len(value) >= _QUOTE_PAIR_LENGTH
        and value[0] == value[-1]
        and value[0] in ("'", '"')
    ):
        value = value[1:-1]
    if not value or any(character.isspace() for character in value):
        raise ValueError("Invalid Arena credential")
    return value


type ProviderFactory = Callable[
    [ArenaConfig, ArenaLedger, Callable[[], str], str | None], ArenaProviders
]


def provider_factory() -> ProviderFactory:
    """只有显式 Arena 启动调用此入口，普通 serve 不冷导入可选 SDK。"""
    module = importlib.import_module("pkddz.server.providers.arena_provider")
    return cast("ProviderFactory", module.ConfiguredProviders)


class CachedSpeech:
    """同台词/音色只合成一次；Show 全量重编译不重复触发本地 IO。"""

    def __init__(self, provider: TTSProvider) -> None:
        """保存显式本地提供方与实例隔离缓存。"""
        self.provider = provider
        self.cache: dict[tuple[str, str], SpeechAudio] = {}
        self.requests: OrderedDict[str, SpeechAudio] = OrderedDict()
        self.expressive = supports_expression(provider)

    async def synthesize(self, text: str, voice_id: str) -> SpeechAudio:
        """复用已成功合成的相同台词与音色；失败不伪造音频。"""
        key = (text, voice_id)
        if key not in self.cache:
            self.cache[key] = await self.provider.synthesize(text, voice_id)
        return self.cache[key]

    async def synthesize_expressive(self, request: SpeechRequest) -> SpeechAudio:
        """Preserve all expressive parameters through live/history caches."""
        key = speech_fingerprint(request)
        if key not in self.requests:
            self.requests[key] = await synthesize_speech(self.provider, request)
        self.requests.move_to_end(key)
        if len(self.requests) > SPEECH_CACHE_SIZE:
            self.requests.popitem(last=False)
        return self.requests[key]


class _ObservedAgent(BaseAgent):
    """只代理原 BaseAgent 的公开协议，观察每次真实驱动 Task 的进入。"""

    def __init__(self, agent: BaseAgent, observe: Callable[[], None]) -> None:
        self._agent = agent
        self._observe = observe
        self.audit = agent.audit
        self.suspension_error = agent.suspension_error

    @property
    def history(self) -> tuple[JsonObject, ...]:
        """委托原同席历史，不创建第二份会话或审计。"""
        return self._agent.history

    async def run_turn(
        self, runtime: TurnRuntime, observation: JsonObject, policy: DriverPolicy
    ) -> TurnOutcome:
        """缓存 agent 恢复时同样观察真实 Task，再委托原 BaseAgent。"""
        self._observe()
        try:
            return await self._agent.run_turn(runtime, observation, policy)
        finally:
            self.suspension_error = self._agent.suspension_error

    async def resume(self) -> None:
        """控制入口只恢复原 BaseAgent，不误把 HTTP 控制 Task 当驱动。"""
        await self._agent.resume()


def _created(
    game_id: str, seats: dict[str, str], identity: str, ts: str
) -> GameCreated:
    return GameCreated.model_validate(
        {
            "game_id": game_id,
            "seq": 0,
            "ts": ts,
            "game_clock_ms": 0,
            "payload": {
                "deal_id": identity + ":0",
                "dealset_id": identity,
                "perm_idx": 0,
                "seat_map": seats,
                "rules_version": "r1",
                "rules_config": asdict(RulesConfig()),
                "prompt_version": "v1",
            },
        }
    )


def _dealt(created: GameCreated, deal: Deal) -> Dealt:
    return Dealt.model_validate(
        {
            "game_id": created.game_id,
            "seq": 1,
            "ts": created.ts,
            "game_clock_ms": 0,
            "payload": {
                "hands": (
                    tuple(sorted((*deal.hands[0], *deal.bottom))),
                    *deal.hands[1:],
                ),
                "bottom": deal.bottom,
                "landlord_seat": 0,
            },
        }
    )


class _CachedTimeline:
    def __init__(self, source: ShowTimelineSource, registry: RuntimeRegistry) -> None:
        self.source = source
        self.registry = registry
        self.cache: dict[tuple[str, int, str], JsonObject] = {}

    async def read(self, game_id: str, overrides: Overrides | None) -> JsonObject:
        state = self.registry.game(game_id).engine.state
        revision = "base"
        if overrides is not None:
            revision = overrides.model_dump_json()
        key = (game_id, state.events[-1].seq, revision + self.source.identity(game_id))
        if key not in self.cache:
            result = await self.source.read(game_id, overrides)
            self.cache = {
                entry: value
                for entry, value in self.cache.items()
                if entry[0] != game_id
            }
            self.cache[key] = result
        return deepcopy(self.cache[key])
