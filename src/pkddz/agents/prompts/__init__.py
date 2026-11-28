"""agents 层的版本化中文提示词资源与无会话渲染入口。"""

import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from importlib.resources import files
from string import Template
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

from pkddz.core import PatternKind, RulesConfig
from pkddz.engine import Budget, Seat

__all__ = ["PromptContext", "PromptTemplate", "RenderedPrompts", "load_prompts"]

type _SeatIndex = Annotated[StrictInt, Field(ge=0, le=2)]
type _NonNegative = Annotated[StrictInt, Field(ge=0)]


class _PlayerData(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)


class _PublicMove(_PlayerData):
    seat: _SeatIndex
    kind: Annotated[PatternKind, Field(strict=False)]
    text: str


class _HistoryEntry(_PublicMove):
    turn_id: _NonNegative


class _Observation(_PlayerData):
    # FR-AGT-05：精确消费 T-09 白名单，不接受 GameState/RefereeView 或私有扩展。
    game_id: str
    turn_id: _NonNegative
    my_seat: _SeatIndex
    my_role: Literal["landlord", "farmer"]
    landlord_seat: Literal[0]
    teammate_seat: _SeatIndex | None
    my_hand: str
    bottom_cards: str
    cards_left: dict[Literal["0", "1", "2"], _NonNegative]
    is_my_turn: bool
    must_lead: bool
    last_move: _PublicMove | None
    history: tuple[_HistoryEntry, ...] = Field(strict=False)
    budget: Budget

    @field_validator("cards_left")
    @classmethod
    def complete_seats(
        cls, value: dict[Literal["0", "1", "2"], int]
    ) -> dict[Literal["0", "1", "2"], int]:
        """剩余张数必须覆盖全部三个座位。"""
        if set(value) != {"0", "1", "2"}:
            raise ValueError("cards_left 必须完整包含 0、1、2")
        return value


@dataclass(frozen=True)
class PromptContext:
    """调用边界提供的身份、本局规则及渲染时的实时剩余预算。

    budget 必须来自该局该回合的可信实时快照，例如 TurnBudget.snapshot()，
    不能使用初始 TurnStarted.budget 或模型参数推算。此处不读取时钟，
    不承担鉴权或预算结算；调用方在同一局锁内取得观测和上下文。
    """

    game_id: str
    turn_id: int
    seat: Seat
    rules_config: RulesConfig
    budget: Budget


@dataclass(frozen=True)
class RenderedPrompts:
    """独立不可变的系统/首条回合消息；version 用于建局事件 prompt_version。

    不持有观测引用或对话历史；局内对话由未来调用方按局、座位独立管理。
    """

    version: str
    system: str
    turn: str


@dataclass(frozen=True)
class PromptTemplate:
    """加载后的不可变模板；同一模板可渲染多局，不保存任何局的数据。"""

    version: str
    system: str
    turn: str

    def render(
        self, observation: Mapping[str, object], *, context: PromptContext
    ) -> RenderedPrompts:
        """渲染完整 T-09 观测，并以可信实时预算替换其中的旧快照。

        Args:
            observation: build_observation 的完整白名单结果，拒绝额外字段。
            context: 与观测身份一致的可信上下文，不是玩家工具参数。

        Returns:
            只含独立字符串的消息及其可写入 GameCreated 的版本。

        Raises:
            ValueError: 白名单、身份绑定或模板占位符不合法。
        """
        player = _Observation.model_validate(observation)
        _check_binding(player, context)
        public = player.model_dump(mode="json")
        public["budget"] = context.budget.model_dump(mode="json")
        values = {
            "prompt_version": self.version,
            "rules_json": _json(asdict(context.rules_config)),
            "observation_json": _json(public),
        }
        return RenderedPrompts(
            version=self.version,
            system=Template(self.system).substitute(values),
            turn=Template(self.turn).substitute(values),
        )


def load_prompts(version: str = "v1") -> PromptTemplate:
    """从安装包加载指定版本的中文模板，不依赖当前工作目录。

    Args:
        version: 当前仅支持精确版本 v1，不作为任意资源路径使用。

    Returns:
        不包含局状态或会话历史的不可变模板。

    Raises:
        ValueError: 版本未发布。
        OSError: 已发布的资源缺失或不可读取。
    """
    if version != "v1":
        raise ValueError(f"未发布的提示词版本：{version}")
    directory = files("pkddz.agents.prompts").joinpath(version)
    return PromptTemplate(
        version=version,
        system=directory.joinpath("system.md").read_text(encoding="utf-8"),
        turn=directory.joinpath("turn.md").read_text(encoding="utf-8"),
    )


def _check_binding(player: _Observation, context: PromptContext) -> None:
    if not isinstance(context.seat, Seat):
        raise ValueError("上下文 seat 必须来自可信 Seat")
    actual = (player.game_id, player.turn_id, player.my_seat)
    expected = (context.game_id, context.turn_id, context.seat)
    if actual != expected:
        raise ValueError("观测与可信上下文的局、回合或座位不一致")


def _json(value: object) -> str:
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2)
    # 保持 JSON 可逆，同时使字符串不能闭合 Markdown 代码围栏或 HTML 标签。
    escapes = {"`": "\\u0060", "<": "\\u003c", ">": "\\u003e", "&": "\\u0026"}
    for character, escaped in escapes.items():
        text = text.replace(character, escaped)
    return text
