"""engine 层 happy-call-rob/v1 的严格类型、固定牌组和新事实信封。"""

import hashlib
from collections.abc import Mapping
from itertools import chain
from typing import Annotated, Literal, Self

from pydantic import Field, StrictBool, StrictInt, field_validator, model_validator

from pkddz.engine.events import Budget
from pkddz.store import LlmCall, StoreError, showmatch

__all__ = [
    "Action",
    "ActionAccepted",
    "Attached",
    "Audited",
    "BidRecord",
    "BidTool",
    "Created",
    "Deal",
    "DealSet",
    "DealStarted",
    "DecisionOpened",
    "Factors",
    "Finished",
    "Header",
    "Locked",
    "Phase",
    "PhysicalSeat",
    "Prepared",
    "RequestStarted",
    "Resumed",
    "RosterSeat",
    "Stamp",
    "Stopped",
    "Suspended",
    "Voided",
    "first_caller",
    "parse_record",
]
type PhysicalSeat = Annotated[StrictInt, Field(ge=0, le=2)]
type Natural = Annotated[StrictInt, Field(ge=0)]
type Positive = Annotated[StrictInt, Field(ge=1)]
type Card = Annotated[StrictInt, Field(ge=0, lt=54)]
type Hand = Annotated[tuple[Card, ...], Field(min_length=17, max_length=17)]
type Hands = tuple[Hand, Hand, Hand]
type Bottom = tuple[Card, Card, Card]
type Seats = tuple[PhysicalSeat, PhysicalSeat, PhysicalSeat]
type Phase = Literal["call", "rob", "reclaim"]
type Action = Literal["call", "no_call", "rob", "no_rob"]
type Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
type RequestId = Annotated[str, Field(min_length=1, max_length=64)]
type Amount = Annotated[str, Field(pattern=r"^(0|[1-9][0-9]*)(\.[0-9]+)?$")]


def first_caller(seed_text: str) -> int:
    """按冻结域前缀与 SHA256 前八字节大端值选择首叫席。"""
    if not isinstance(seed_text, str):
        raise ValueError("seed_text 必须为文本")
    value = hashlib.sha256(("happy-call-rob/v1\n" + seed_text).encode()).digest()
    return int.from_bytes(value[:8], "big") % 3


class Deal(showmatch.ShowModel):
    """外部注入的 schema1 一副；不生成、不重新洗牌。"""

    idx: PhysicalSeat
    hands: Hands
    bottom: Bottom
    landlord_seat: Annotated[StrictInt, Field(ge=0, le=0)]

    @model_validator(mode="after")
    def conserve(self) -> Self:
        """要求排序规范牌组恰含全部 54 张牌一次。"""
        cards = (*chain.from_iterable(self.hands), *self.bottom)
        if len(set(cards)) != len(cards) or set(cards) != set(range(54)):
            raise ValueError("牌组不守恒")
        if any(tuple(sorted(hand)) != hand for hand in self.hands):
            raise ValueError("手牌必须规范升序")
        if tuple(sorted(self.bottom)) != self.bottom:
            raise ValueError("底牌必须规范升序")
        return self


class DealSet(showmatch.ShowModel):
    """可信调用者经公开 create_dealset(seed,3) 准备的规范输入。"""

    version: Annotated[StrictInt, Field(ge=1, le=1)]
    seed: str
    count: Annotated[StrictInt, Field(ge=3, le=3)]
    deals: tuple[Deal, Deal, Deal]

    @model_validator(mode="after")
    def indices(self) -> Self:
        """固定三副按 0/1/2 顺序；禁止副身份重排。"""
        if tuple(deal.idx for deal in self.deals) != (0, 1, 2):
            raise ValueError("牌组顺序错误")
        return self


class RosterSeat(showmatch.ShowModel):
    """物理席身份；human 仅保留枚举，无签发或真人活体链路。"""

    physical_seat: PhysicalSeat
    participant_id: Annotated[str, Field(min_length=1)]
    actor_kind: Literal["human", "bot", "model"]
    provider: str
    model_id: str | None
    display_name: str


class Header(showmatch.ShowModel):
    """私有归档配置和三副已录牌组，绝不进入模型观测。"""

    format: Literal["pkddz-showmatch-header/v1"] = "pkddz-showmatch-header/v1"
    game_id: Annotated[str, Field(min_length=1)]
    mode_id: Literal["happy-call-rob/v1"] = "happy-call-rob/v1"
    play_contract: Literal["05-v0.7/wire-v0.6/r1"] = "05-v0.7/wire-v0.6/r1"
    seed_text: str
    dealset_id: Digest
    dealset_json: DealSet
    first_caller: PhysicalSeat
    max_redeals: Annotated[StrictInt, Field(ge=2, le=2)] = 2
    base: Annotated[StrictInt, Field(ge=1, le=1)] = 1
    roster: tuple[RosterSeat, RosterSeat, RosterSeat]
    game_cap_usd: Amount
    model_config_digest: Digest

    @model_validator(mode="after")
    def identities(self) -> Self:
        """核验规范摘要、首叫哈希、固定顺序和唯一参与者。"""
        if self.seed_text != self.dealset_json.seed:
            raise ValueError("seed 身份冲突")
        if (
            showmatch.digest(self.dealset_json.model_dump(mode="json"))
            != self.dealset_id
        ):
            raise ValueError("牌组摘要冲突")
        if self.first_caller != first_caller(self.seed_text):
            raise ValueError("首叫哈希冲突")
        if tuple(seat.physical_seat for seat in self.roster) != (0, 1, 2):
            raise ValueError("roster 必须按物理席排序")
        if len({seat.participant_id for seat in self.roster}) != len(self.roster):
            raise ValueError("参与者必须唯一")
        return self


class Stamp(showmatch.ShowModel):
    """可信外部时间输入；game_clock 排除暂停，绝不内部读时钟。"""

    ts: str
    game_clock_ms: Natural

    @field_validator("ts")
    @classmethod
    def timestamp(cls, value: str) -> str:
        """与持久信封采用同一显式 UTC 时间约束。"""
        return showmatch.Record.timestamp(value)


class Created(showmatch.ShowModel):
    """创建私有归档事实。"""

    header: Header


class DealStarted(showmatch.ShowModel):
    """已准备牌组中的本副发牌事实。"""

    deal_attempt: PhysicalSeat
    deal_id: str
    first_actor: PhysicalSeat
    hands: Hands
    bottom: Bottom


class DecisionOpened(showmatch.ShowModel):
    """一次不可重开的竞叫决策及初始预算。"""

    decision_id: Positive
    phase: Phase
    actor_seat: PhysicalSeat
    legal_actions: tuple[Action, Action]
    budget: Budget
    deadline_ms: Natural


class RequestStarted(showmatch.ShowModel):
    """共享 ledger 预留之后、真实发送之前的可信持久钩子。"""

    decision_id: Positive
    physical_seat: PhysicalSeat
    request_id: RequestId
    attempt_id: Annotated[str, Field(min_length=1)]
    model_id: Annotated[str, Field(min_length=1)]
    reservation_key: Annotated[str, Field(min_length=1)]


class Audited(showmatch.JsonModel):
    """完整调用保存在独立审计叶；此处验证 envelope 的物理身份。"""

    decision_id: Positive
    physical_seat: PhysicalSeat
    seat_space: Literal["physical"]
    call: showmatch.FrozenJson

    @model_validator(mode="after")
    def identity(self) -> Self:
        """完整旧 LlmCall 重新验证，物理席和决策必须一致。"""
        call = LlmCall.model_validate(showmatch.thaw_json(self.call))
        if (call.turn_id, call.seat) != (self.decision_id, self.physical_seat):
            raise ValueError("审计 call 身份冲突")
        return self


class BidTool(showmatch.JsonModel):
    """一次查询或提交工具事实。"""

    decision_id: Positive
    physical_seat: PhysicalSeat
    tool: Literal["submit_bid", "get_bid_rules", "get_bid_observation"]
    args: showmatch.FrozenJson
    ok: StrictBool
    ms: Natural
    response: showmatch.FrozenJson


class ActionAccepted(showmatch.ShowModel):
    """由 reducer 重算并核对 after 值的竞叫动作。"""

    decision_id: Positive
    deal_attempt: PhysicalSeat
    physical_seat: PhysicalSeat
    request_id: RequestId
    action: Action
    candidate_after: PhysicalSeat | None
    rob_count_after: Annotated[StrictInt, Field(ge=0, le=3)]


class Voided(showmatch.ShowModel):
    """全不叫作废，不产生输赢。"""

    deal_attempt: PhysicalSeat
    reason: Literal["all_no_call"]


class Locked(showmatch.ShowModel):
    """唯一底牌揭示和物理到引擎映射事实。"""

    deal_attempt: PhysicalSeat
    landlord_physical_seat: PhysicalSeat
    engine_to_physical: Seats
    rob_count: Annotated[StrictInt, Field(ge=0, le=3)]
    base: Annotated[StrictInt, Field(ge=1, le=1)]
    bottom: Bottom


class Suspended(showmatch.ShowModel):
    """冻结当前决策或出牌回合；不判负、不增加预算。"""

    phase: Phase | None
    decision_id: Positive | None
    play_turn_id: Positive | None
    cause: Literal[
        "manual",
        "provider_error",
        "audit_error",
        "storage_error",
        "model_input",
        "budget_blocked",
    ]
    remaining_budget: Budget | None


class Resumed(showmatch.ShowModel):
    """只恢复该 owner 当前暂停。"""

    suspension_seq: Natural


class Stopped(showmatch.ShowModel):
    """表演停止，无 scores、无 GameForfeited。"""

    reason: Literal[
        "manual", "all_no_call_limit", "timeout", "tool_budget", "no_submit"
    ]
    fault_physical_seat: PhysicalSeat | None


class Prepared(showmatch.JsonModel):
    """可信预期 canonical 建局事实摘要。"""

    canonical_digest: Digest
    deal_id: str
    engine_seat_map: showmatch.FrozenJson
    engine_to_physical: Seats

    @field_validator("engine_seat_map")
    @classmethod
    def seats(cls, value: showmatch.FrozenJson) -> showmatch.FrozenJson:
        """映射必须为三个非空身份字符串；容器由基类冻结。"""
        if not isinstance(value, Mapping) or set(value) != {"0", "1", "2"}:
            raise ValueError("准备席映射形状错误")
        if any(not isinstance(item, str) or not item for item in value.values()):
            raise ValueError("准备席身份无效")
        return value


class Attached(showmatch.ShowModel):
    """真实公开 store 事务后的挂接见证。"""

    canonical_digest: Digest
    engine_seq: Annotated[StrictInt, Field(ge=1, le=1)]


class Factors(showmatch.ShowModel):
    """与 core ShowFactors 对应，额外独立保存成功抢次数。"""

    rob_count: Annotated[StrictInt, Field(ge=0, le=3)]
    bombs: Natural
    rockets: Natural
    spring: StrictBool
    anti_spring: StrictBool


class Finished(showmatch.ShowModel):
    """仅声明 canonical 结果引用；消费方仍须验证真实出牌事实。"""

    engine_result_seq: Natural
    termination: Literal["finished", "forfeited"]
    show_factors: Factors | None
    show_multiplier: Positive | None
    show_scores: tuple[StrictInt, StrictInt, StrictInt] | None
    official_scores_engine: tuple[StrictInt, StrictInt, StrictInt]
    official_scores_physical: tuple[StrictInt, StrictInt, StrictInt]


type Payload = (
    Created
    | DealStarted
    | DecisionOpened
    | RequestStarted
    | Audited
    | BidTool
    | ActionAccepted
    | Voided
    | Locked
    | Suspended
    | Resumed
    | Stopped
    | Prepared
    | Attached
    | Finished
)
_PAYLOADS: dict[str, type[Payload]] = {
    "ShowmatchCreated": Created,
    "BidDealStarted": DealStarted,
    "BidDecisionOpened": DecisionOpened,
    "BidRequestStarted": RequestStarted,
    "BidCallAudited": Audited,
    "BidToolCalled": BidTool,
    "BidActionAccepted": ActionAccepted,
    "BidDealVoided": Voided,
    "BidLandlordLocked": Locked,
    "ShowmatchSuspended": Suspended,
    "ShowmatchResumed": Resumed,
    "ShowmatchStopped": Stopped,
    "PlayPrepared": Prepared,
    "PlayAttached": Attached,
    "ShowmatchFinished": Finished,
}


class BidRecord(showmatch.Record):
    """独立方言信封；typed_payload 解析后仍保留递归冻结的磁盘形状。"""

    @model_validator(mode="after")
    def validate_payload(self) -> Self:
        """拒绝未知类型和额外字段；绝不扩展旧 Event 联合。"""
        self.typed_payload()
        return self

    def typed_payload(self) -> Payload:
        """返回严格新 payload；非法记录抛 ValueError。"""
        model = _PAYLOADS.get(self.type)
        if model is None:
            raise ValueError("未知竞叫事实")
        return model.model_validate_json(
            showmatch.canonical_json(showmatch.thaw_json(self.payload))
        )


def parse_record(record: showmatch.Record) -> BidRecord:
    """从 store 容器进入语义层时重新严格验证，拒绝旁路构造。"""
    try:
        return BidRecord.model_validate_json(record.model_dump_json())
    except ValueError:
        failure = StoreError("竞叫记录无效")
    raise failure from None
