"""engine 层的不可变事件模型：逐字段承载 05 §2 的事实，不做 IO。"""

from collections.abc import Mapping
from datetime import datetime, timedelta
from enum import IntEnum
from types import MappingProxyType
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    JsonValue,
    StrictBool,
    StrictInt,
    TypeAdapter,
    field_serializer,
    field_validator,
)

from pkddz.core import PatternKind

_SEAT_COUNT = 3
_JSON_ADAPTER = TypeAdapter(JsonValue)
type NonNegative = Annotated[StrictInt, Field(ge=0)]
type WinnerSide = Literal["landlord", "farmers"]
type Scores = tuple[StrictInt, StrictInt, StrictInt]
type CardIds = tuple[Annotated[StrictInt, Field(ge=0, lt=54)], ...]
type FrozenJson = (
    bool | int | float | str | tuple[FrozenJson, ...] | Mapping[str, FrozenJson] | None
)


class Seat(IntEnum):
    """三个按出牌顺序排列的座位；正式赛地主固定为 0。"""

    LANDLORD = 0
    FARMER_ONE = 1
    FARMER_TWO = 2


def _seat(value: object) -> Seat:
    if isinstance(value, Seat):
        return value
    if type(value) is not int or not 0 <= value < _SEAT_COUNT:
        raise ValueError("seat 必须是 0、1、2 的整数")
    return Seat(value)


type SeatValue = Annotated[Seat, BeforeValidator(_seat)]


def _freeze(value: JsonValue) -> FrozenJson:
    if isinstance(value, dict):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    return value


def _json(value: FrozenJson) -> JsonValue:
    if isinstance(value, Mapping):
        return {key: _json(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_json(item) for item in value]
    return value


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class WireMove(_Model):
    """冻结的四字段 Move；语义由 apply 按该局规则核验。"""

    kind: PatternKind
    main_rank: StrictInt
    length: Annotated[StrictInt, Field(ge=1)]
    text: str


class Budget(_Model):
    """TurnStarted 中的预算快照；扣费和时钟行为属于 T-11。"""

    time_left_ms: NonNegative
    queries_left: NonNegative
    submits_left: NonNegative


class EventRulesConfig(_Model):
    """05 §6.3 的配置字段；与 core.RulesConfig 的内部表示分离。"""

    version: str = "r1"
    kicker_same_rank_as_main: StrictBool
    plane_wings_allow_bomb_cards: StrictBool
    allow_four_with_two: StrictBool
    allow_rocket_as_pair_kicker: StrictBool


class GameCreatedPayload(_Model):
    """保存牌组、轮座、选手及规则版本等建局事实。"""

    deal_id: str
    dealset_id: str
    perm_idx: Annotated[StrictInt, Field(ge=0, le=5)]
    seat_map: Mapping[str, str]
    rules_version: str
    rules_config: EventRulesConfig
    prompt_version: str

    @field_validator("seat_map")
    @classmethod
    def validate_seats(cls, value: Mapping[str, str]) -> Mapping[str, str]:
        """复制并冻结完整的三座位映射，拒绝缺座或多座。"""
        if set(value) != {"0", "1", "2"}:
            raise ValueError("seat_map 必须包含且仅包含三个座位")
        return MappingProxyType(dict(value))

    @field_serializer("seat_map")
    def serialize_seats(self, value: Mapping[str, str]) -> dict[str, str]:
        """保持 wire seat_map 为字符串键的 JSON 对象。"""
        return dict(value)


class DealtPayload(_Model):
    """保存三家手牌及已包含于地主手牌的公开底牌。"""

    hands: tuple[CardIds, CardIds, CardIds]
    bottom: Annotated[CardIds, Field(min_length=3, max_length=3)]
    landlord_seat: Annotated[StrictInt, Field(ge=0, le=0)]


class TurnStartedPayload(_Model):
    """保存回合首出 / 跟牌条件及预算快照。"""

    turn_id: NonNegative
    seat: SeatValue
    lead: StrictBool
    prev_move: WireMove | None
    prev_seat: SeatValue | None
    deadline_ms: NonNegative
    budget: Budget


class ToolCalledPayload(_Model):
    """保存一次工具调用的事实，参数容器递归冻结。"""

    turn_id: NonNegative
    seat: SeatValue
    tool: str
    args: FrozenJson
    ok: StrictBool
    ms: NonNegative

    @field_validator("args", mode="before")
    @classmethod
    def freeze_args(cls, value: object) -> FrozenJson:
        """复制所有 JSON 容器，阻止调用方修改已创建事件。"""
        return _freeze(_JSON_ADAPTER.validate_python(value))

    @field_validator("args")
    @classmethod
    def freeze_validated_args(cls, value: FrozenJson) -> FrozenJson:
        """Pydantic 归一化容器后再次冻结，不保留可变字典。"""
        return _freeze(_json(value))

    @field_serializer("args")
    def serialize_args(self, value: FrozenJson) -> JsonValue:
        """将不可变参数恢复为同形 JSON。"""
        return _json(value)


class ActionRejectedPayload(_Model):
    """记录提交被拒绝的事实，不在折叠时执行判罚。"""

    turn_id: NonNegative
    seat: SeatValue
    request_id: str
    raw: str
    reason_code: str
    message: str
    attempts_left: NonNegative


class ActionPlayedPayload(_Model):
    """保存被接受的动作、具体牌及不参与规则运算的演出信息。"""

    turn_id: NonNegative
    seat: SeatValue
    request_id: str
    move: WireMove
    card_ids: CardIds
    taunt: str | None
    emotion: str | None
    reason: str | None


class TurnSuspendedPayload(_Model):
    """记录平台或人工暂停的原因。"""

    turn_id: NonNegative
    cause: Literal["provider_error", "manual", "budget_exhausted_tournament"]
    detail: str


class TurnResumedPayload(_Model):
    """记录原回合恢复，不创建新回合。"""

    turn_id: NonNegative


class GameFinishedPayload(_Model):
    """记录已结算的正常结束结果；分数原样保留。"""

    winner_side: WinnerSide
    scores: Scores
    bombs: NonNegative
    rockets: NonNegative
    spring: StrictBool
    anti_spring: StrictBool


class GameForfeitedPayload(_Model):
    """记录外部判罚的结果，不重新执行计分或判罚。"""

    fault_seat: SeatValue
    fault_agent: str
    cause: Literal["illegal_twice", "timeout", "tool_budget", "no_submit"]
    winner_side: WinnerSide
    scores: Scores


class _Event(_Model):
    game_id: str
    seq: NonNegative
    ts: str
    game_clock_ms: NonNegative

    @field_validator("ts")
    @classmethod
    def validate_timestamp(cls, value: str) -> str:
        """仅接受 ISO-8601 UTC 时间，保留原始文本保证重放稳定。"""
        timestamp = datetime.fromisoformat(value)
        if "T" not in value or timestamp.utcoffset() != timedelta(0):
            raise ValueError("ts 必须是 ISO-8601 UTC 时间")
        return value


class GameCreated(_Event):
    """建局事件。"""

    type: Literal["GameCreated"] = "GameCreated"
    payload: GameCreatedPayload


class Dealt(_Event):
    """发牌事件。"""

    type: Literal["Dealt"] = "Dealt"
    payload: DealtPayload


class TurnStarted(_Event):
    """开始回合事件。"""

    type: Literal["TurnStarted"] = "TurnStarted"
    payload: TurnStartedPayload


class ToolCalled(_Event):
    """工具调用事件。"""

    type: Literal["ToolCalled"] = "ToolCalled"
    payload: ToolCalledPayload


class ActionRejected(_Event):
    """动作拒绝事件。"""

    type: Literal["ActionRejected"] = "ActionRejected"
    payload: ActionRejectedPayload


class ActionPlayed(_Event):
    """动作接受事件，PASS 也保留在历史中。"""

    type: Literal["ActionPlayed"] = "ActionPlayed"
    payload: ActionPlayedPayload


class TurnSuspended(_Event):
    """暂停事件。"""

    type: Literal["TurnSuspended"] = "TurnSuspended"
    payload: TurnSuspendedPayload


class TurnResumed(_Event):
    """恢复事件。"""

    type: Literal["TurnResumed"] = "TurnResumed"
    payload: TurnResumedPayload


class GameFinished(_Event):
    """正常结束事件。"""

    type: Literal["GameFinished"] = "GameFinished"
    payload: GameFinishedPayload


class GameForfeited(_Event):
    """判负结束事件。"""

    type: Literal["GameForfeited"] = "GameForfeited"
    payload: GameForfeitedPayload


type Event = Annotated[
    GameCreated
    | Dealt
    | TurnStarted
    | ToolCalled
    | ActionRejected
    | ActionPlayed
    | TurnSuspended
    | TurnResumed
    | GameFinished
    | GameForfeited,
    Field(discriminator="type"),
]
