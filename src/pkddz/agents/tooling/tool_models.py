"""agents 层五工具的唯一字段定义；Schema 导出只读取这些 Pydantic 模型。"""

from dataclasses import dataclass
from typing import Annotated, Literal, cast

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    JsonValue,
    RootModel,
    SerializerFunctionWrapHandler,
    StrictBool,
    StrictInt,
    StrictStr,
    model_serializer,
)

from pkddz.core import PatternKind
from pkddz.engine import Budget, EventRulesConfig, WireMove

type NonNegative = Annotated[StrictInt, Field(ge=0)]
type SeatNumber = Annotated[StrictInt, Field(ge=0, le=2)]
type Emotion = Literal[
    "neutral", "thinking", "smug", "shocked", "happy", "sad", "angry"
]
type ReasonCode = Literal[
    "PARSE_ERROR",
    "NOT_IN_HAND",
    "INVALID_PATTERN",
    "CANNOT_BEAT",
    "MUST_PLAY",
    "STALE_TURN",
    "NOT_YOUR_TURN",
    "BUDGET_EXHAUSTED",
    "GAME_OVER",
]
_TAUNT_LIMIT = 30
_REASON_LIMIT = 40


def _truncate_taunt(value: object) -> object:
    if isinstance(value, str):
        return value[:_TAUNT_LIMIT]
    return value


def _truncate_reason(value: object) -> object:
    if isinstance(value, str):
        return value[:_REASON_LIMIT]
    return value


class ToolModel(BaseModel):
    """冻结数据且拒绝未知字段、隐式字符串/数字转换。"""

    model_config = ConfigDict(frozen=True, extra="forbid")


class GetRulesArgs(ToolModel):
    """get_rules 的空参数；身份绝不放在工具参数中。"""


class GetObservationArgs(ToolModel):
    """get_observation 的空参数。"""


class ListLegalActionsArgs(ToolModel):
    """按牌型筛选、从 1 开始分页；固定顺序不表示优劣。"""

    kind: PatternKind | None = None
    page: Annotated[StrictInt, Field(ge=1)] = 1
    page_size: Annotated[StrictInt, Field(ge=1, le=200)] = 50


class GetCardCounterArgs(ToolModel):
    """get_card_counter 的空参数。"""


class SubmitActionArgs(ToolModel):
    """提交文本及可选演出字段；超长台词/理由按 05 截断。"""

    turn_id: NonNegative
    request_id: Annotated[StrictStr, Field(max_length=64)]
    cards: StrictStr
    taunt: (
        Annotated[
            StrictStr, BeforeValidator(_truncate_taunt), Field(max_length=_TAUNT_LIMIT)
        ]
        | None
    ) = None
    emotion: Emotion | None = None
    reason: (
        Annotated[
            StrictStr,
            BeforeValidator(_truncate_reason),
            Field(max_length=_REASON_LIMIT),
        ]
        | None
    ) = None


class GetRulesResult(ToolModel):
    """05 §3.1 的规则、正式分与预算说明。"""

    rules_version: str
    rules_config: EventRulesConfig
    scoring: str
    budget_policy: str
    text: str


class PublicMove(ToolModel):
    """只含公开座位、牌型、牌面，不含具体牌 ID 或演出字段。"""

    seat: SeatNumber
    kind: PatternKind
    text: str


class HistoryEntry(PublicMove):
    """所有座位的公开动作（包括 PASS）。"""

    turn_id: NonNegative


class Observation(ToolModel):
    """05 §3.2 完整玩家观测；数据只能由 T09 的白名单投影填充。"""

    game_id: str
    turn_id: NonNegative
    my_seat: SeatNumber
    my_role: Literal["landlord", "farmer"]
    landlord_seat: SeatNumber
    teammate_seat: SeatNumber | None
    my_hand: str
    bottom_cards: str
    cards_left: dict[Literal["0", "1", "2"], NonNegative]
    is_my_turn: bool
    must_lead: bool
    last_move: PublicMove | None
    history: list[HistoryEntry]
    budget: Budget


class LegalAction(ToolModel):
    """05 §3.3 的公开动作，仅保留 kind/text。"""

    kind: PatternKind
    text: str


class ListLegalActionsResult(ToolModel):
    """筛选后的总数、分页结果及该筛选集合的牌型计数。"""

    total: NonNegative
    page: Annotated[StrictInt, Field(ge=1)]
    page_size: Annotated[StrictInt, Field(ge=1, le=200)]
    order_note: str
    actions: list[LegalAction]
    kinds_summary: dict[PatternKind, NonNegative]


class GetCardCounterResult(ToolModel):
    """仅以自己的手牌和公开动作计算两名对手合计剩余点数。"""

    played: dict[str, NonNegative]
    unseen_by_me: dict[str, NonNegative]
    note: str


class _Submission(ToolModel):
    duplicate: StrictBool = False

    @model_serializer(mode="wrap")
    def serialize_response(
        self, handler: SerializerFunctionWrapHandler
    ) -> dict[str, JsonValue]:
        """Q018：首次响应省略 duplicate；重放仅在副本附加 true。"""
        result = cast("dict[str, JsonValue]", handler(self))
        if not self.duplicate:
            result.pop("duplicate", None)
        return result


class SubmitActionSuccess(_Submission):
    """05 §3.5 成功形状及 Q018 可选布尔重放标记。"""

    ok: Literal[True]
    move: WireMove
    game_over: bool


class SubmitActionFailure(_Submission):
    """05 §3.5 原始拒绝形状；不泄露他家手牌。"""

    ok: Literal[False]
    reason_code: ReasonCode
    message: str
    attempts_left: NonNegative


class SubmitActionResult(
    RootModel[
        Annotated[SubmitActionSuccess | SubmitActionFailure, Field(discriminator="ok")]
    ]
):
    """成功/拒绝为同一返回模型，序列化保留原始 wire 对象，不增加 root 字段。"""

    model_config = ConfigDict(frozen=True)


type ToolResult = (
    GetRulesResult
    | Observation
    | ListLegalActionsResult
    | GetCardCounterResult
    | SubmitActionSuccess
    | SubmitActionFailure
)


@dataclass(frozen=True)
class ToolDefinition:
    """同一工具的名字、描述、参数模型和返回模型供四种 Schema 包装器读取。"""

    name: str
    description: str
    parameters: type[ToolModel]
    result: type[ToolModel] | type[SubmitActionResult]


TOOL_DEFINITIONS = (
    ToolDefinition("get_rules", "读取本局规则和预算说明", GetRulesArgs, GetRulesResult),
    ToolDefinition(
        "get_observation", "读取完整本人观测", GetObservationArgs, Observation
    ),
    ToolDefinition(
        "list_legal_actions",
        "分页列出合法动作，固定排序不代表优劣",
        ListLegalActionsArgs,
        ListLegalActionsResult,
    ),
    ToolDefinition(
        "get_card_counter",
        "读取公开记牌器",
        GetCardCounterArgs,
        GetCardCounterResult,
    ),
    ToolDefinition(
        "submit_action",
        "提交当前回合动作",
        SubmitActionArgs,
        SubmitActionResult,
    ),
)
