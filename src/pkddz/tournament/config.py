"""tournament 层严格加载 05 §6 的赛道及引用配置，不加载供应商 SDK。"""

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal, override

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StrictInt,
    ValidationError,
    field_validator,
)

from pkddz.core import RulesConfig
from pkddz.engine import Budget, EventRulesConfig
from pkddz.tournament.dealset import DealSet, load_dealset

_SEATS = 3
type Positive = Annotated[StrictInt, Field(gt=0)]
type Identifier = Annotated[str, Field(min_length=1, pattern=r"^[\w-]+$")]


class ConfigError(ValueError):
    """配置无效；错误只包含字段名或固定说明，不回显输入秘密。"""


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class BudgetConfig(_Model):
    """05 §6.2 回合预算；纠正仍限两次，由真实 T12/T11 执行。"""

    turn_time_ms: Positive
    queries: Annotated[StrictInt, Field(ge=0, le=16)]
    submits: Annotated[StrictInt, Field(ge=1, le=2)]

    def snapshot(self) -> Budget:
        """转换为引擎公开的不可变预算。"""
        return Budget(
            time_left_ms=self.turn_time_ms,
            queries_left=self.queries,
            submits_left=self.submits,
        )


class RetryConfig(_Model):
    """保留赛道重试配置，交供应商驱动消费。"""

    max_attempts: Positive
    backoff_base_ms: Annotated[StrictInt, Field(ge=0)]
    backoff_max_ms: Annotated[StrictInt, Field(ge=0)]

    @field_validator("backoff_max_ms")
    @classmethod
    def validate_backoff(cls, value: int) -> int:
        """禁止负退避；base/max 关系在加载边界统一验证。"""
        return value


class TrackConfig(_Model):
    """冻结字段严格对应 05 §6.2，不接受内联选手或测试规模替换。"""

    id: Identifier
    name: Annotated[str, Field(min_length=1)]
    dealset: Annotated[str, Field(min_length=1)]
    agents: tuple[Identifier, ...]
    rules: Annotated[str, Field(min_length=1)]
    budget: BudgetConfig
    retry: RetryConfig
    cost_cap_usd: Annotated[Decimal, Field(ge=0)]
    max_parallel_games: Positive

    @field_validator("agents", mode="before")
    @classmethod
    def validate_agents(cls, value: object) -> object:
        """拒绝重复或错误数量的选手，避免轮座串位。"""
        if not isinstance(value, list | tuple) or len(value) != _SEATS:
            raise ValueError("赛道需要三名选手")
        if any(not isinstance(item, str) for item in value):
            raise ValueError("选手 ID 必须是字符串")
        if len(set(value)) != _SEATS:
            raise ValueError("选手 ID 必须不同")
        return tuple(value)

    @field_validator("cost_cap_usd", mode="before")
    @classmethod
    def validate_cost(cls, value: object) -> object:
        """布尔费用不可当作 0/1，非有限金额由模型拒绝。"""
        if isinstance(value, bool):
            raise ValueError("费用上限必须是金额")
        return value


class AgentConfig(_Model):
    """05 §6.1 选手配置；供应商并发以 provider 为共享范围。"""

    id: Identifier
    display_name: Annotated[str, Field(min_length=1)]
    provider: Literal["bot", "openai", "anthropic", "gemini", "mcp_external"]
    model_id: Annotated[str, Field(min_length=1)]
    params: dict[str, JsonValue]
    prompt_version: Annotated[str, Field(min_length=1)]
    api_key_env: str
    concurrency: Positive
    character: str
    voice: dict[str, JsonValue]


@dataclass(frozen=True)
class LoadedTrack:
    """已解析且引用完整的赛道，root 是引用配置的共同根目录。"""

    config: TrackConfig
    agents: tuple[AgentConfig, ...]
    rules: RulesConfig
    dealset: DealSet
    root: Path


def read_yaml(path: Path) -> object:
    """安全读取单一 YAML 映射；拒绝重复键，错误不包含原始输入。"""
    payload = _checked_yaml(path)
    if isinstance(payload, ConfigError):
        raise payload
    return payload


def _checked_yaml(path: Path) -> object:
    try:
        payload = _parse_yaml(path.read_text(encoding="utf-8"))
    except (yaml.YAMLError, UnicodeError):
        return ConfigError("YAML 格式无效或含重复字段")
    except ConfigError:
        return ConfigError("YAML 字段必须是唯一字符串")
    if not isinstance(payload, dict):
        return ConfigError("YAML 顶层必须是对象")
    return payload


class _Loader(yaml.SafeLoader):
    @override
    def construct_mapping(
        self, node: yaml.MappingNode, deep: bool = False
    ) -> dict[object, object]:
        mapping: dict[object, object] = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str) or key in mapping:
                raise ConfigError("YAML 字段必须是唯一字符串")
            mapping[key] = self.construct_object(value_node, deep=deep)
        return mapping


def _parse_yaml(content: str) -> object:
    loader = _Loader(content)
    try:
        return loader.get_single_data()
    finally:
        loader.dispose()


def load_track(path: Path, *, root: Path | None = None) -> LoadedTrack:
    """读取赛道、三选手、规则与内容寻址牌组；坏引用抛 ConfigError/OSError。

    标准 configs/tracks 路径以项目根解析引用；root 可隔离整套运行数据。
    """
    if root is None:
        root = path.resolve().parents[2]
    loaded = _checked_track(path, root)
    if isinstance(loaded, ConfigError):
        # 在处理原异常的栈帧退出后再抛出；from None 仍会留下原 __context__。
        raise loaded
    return loaded


def _checked_track(path: Path, root: Path) -> LoadedTrack | ConfigError:
    try:
        config = TrackConfig.model_validate(read_yaml(path))
        agents = tuple(_load_agent(root, agent_id) for agent_id in config.agents)
        rules = EventRulesConfig.model_validate(read_yaml(root / config.rules))
        dealset = load_dealset(root / config.dealset)
        _validate_loaded(config, agents)
    except ValidationError as error:
        fields = ", ".join(_error_fields(error))
        return ConfigError(f"配置字段无效：{fields}")
    except ConfigError as error:
        return ConfigError(str(error))
    return LoadedTrack(config, agents, RulesConfig(**rules.model_dump()), dealset, root)


def _error_fields(error: ValidationError) -> list[str]:
    schema = _SCHEMAS.get(error.title)
    return [
        _safe_path(item["loc"], schema) for item in error.errors(include_input=False)
    ]


_SCHEMAS: dict[str, type[BaseModel]] = {
    "TrackConfig": TrackConfig,
    "AgentConfig": AgentConfig,
    "EventRulesConfig": EventRulesConfig,
}
_NESTED_SCHEMAS: dict[tuple[type[BaseModel], str], type[BaseModel]] = {
    (TrackConfig, "budget"): BudgetConfig,
    (TrackConfig, "retry"): RetryConfig,
}


def _safe_path(location: tuple[str | int, ...], schema: type[BaseModel] | None) -> str:
    parts = []
    for segment in location:
        part, schema = _safe_segment(segment, schema)
        parts.append(part)
    return ".".join(parts)


def _safe_segment(
    segment: str | int, schema: type[BaseModel] | None
) -> tuple[str, type[BaseModel] | None]:
    if schema is None or not isinstance(segment, str):
        return "<unknown>", None
    if segment not in schema.model_fields:
        return "<unknown>", None
    return segment, _NESTED_SCHEMAS.get((schema, segment))


def _load_agent(root: Path, agent_id: str) -> AgentConfig:
    agent = AgentConfig.model_validate(
        read_yaml(root / "configs" / "agents" / f"{agent_id}.yaml")
    )
    if agent.id != agent_id:
        raise ConfigError("选手配置 id 与引用不符")
    return agent


def _validate_loaded(config: TrackConfig, agents: tuple[AgentConfig, ...]) -> None:
    if config.retry.backoff_max_ms < config.retry.backoff_base_ms:
        raise ConfigError("最大退避不得小于基础退避")
    prompts = {agent.prompt_version for agent in agents}
    if len(prompts) != 1:
        raise ConfigError("冻结 GameCreated 仅容纳一个 prompt_version，赛道必须一致")
