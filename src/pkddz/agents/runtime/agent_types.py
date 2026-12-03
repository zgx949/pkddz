"""agents 层的适配器内部协议；不是新增的 HTTP/MCP/wire 契约。"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal, Protocol

from pkddz.agents.audit.agent_cost import Usage
from pkddz.engine import CallOutcome, Seat
from pkddz.store import JsonObject

type FaultCause = Literal["timeout", "tool_budget", "no_submit"]
type Wait = Callable[[int], Awaitable[None]]


class ProviderFailure(StrEnum):
    """仅这些明确的平台归责可重试、退款。"""

    NETWORK = "network"
    RATE_LIMIT = "429"
    SERVER = "5xx"
    OVERLOADED = "overloaded"


class RetryableProviderError(RuntimeError):
    """供应商适配器确认的平台失败；原异常可用 raise ... from 保留。"""

    def __init__(
        self, kind: ProviderFailure, detail: str, *, usage: Usage | None = None
    ) -> None:
        """携带明确分类及可选实际 usage；缺失 usage 标记费用不完整。"""
        if not isinstance(kind, ProviderFailure):
            raise ValueError("平台错误必须有明确分类")
        super().__init__(detail)
        self.kind = kind
        self.usage = usage


class AgentFaultError(RuntimeError):
    """仅可信边界确认的玩家超时/工具耗尽/不提交；交 T10 判罚。"""

    def __init__(self, cause: FaultCause) -> None:
        """保存冻结的 T10 fault 名称，不从任意异常猜测归责。"""
        if cause not in ("timeout", "tool_budget", "no_submit"):
            raise ValueError("玩家归责须使用冻结 T10 cause")
        super().__init__(cause)
        self.cause = cause


class ProviderSuspendedError(RuntimeError):
    """有限重试耗尽；由 __cause__ 保留最后的平台错误。"""


class ModelCallError(RuntimeError):
    """已脱敏的上游拒绝或响应格式故障；仅当前模型回合可本地保底。"""

    def __init__(self, detail: str, *, usage: Usage | None = None) -> None:
        """保留可确认 usage；未知支出交预算层保守核销。"""
        super().__init__(detail)
        self.usage = usage


class ProviderAdmissionError(RuntimeError):
    """本地预算、身份或会话准入拒绝；绝不触发模型故障保底。"""


class ModelUsageError(ModelCallError):
    """缺失实际 usage；已预留的严格预算必须保留核对，不冒充零费用。"""


AgentFault = AgentFaultError
ProviderSuspended = ProviderSuspendedError


class UncertainExecutionError(RuntimeError):
    """已结算但没有可信缓存的执行不能盲目再次执行。"""


@dataclass(frozen=True)
class AgentIdentity:
    """每实例固定一局一座位；不接受模型提供身份。"""

    game_id: str
    seat: Seat
    agent_id: str
    model_id: str

    def __post_init__(self) -> None:
        """拒绝裸整数座位或空身份。"""
        if not isinstance(self.seat, Seat):
            raise ValueError("需要可信 Seat")
        if not all((self.game_id, self.agent_id, self.model_id)):
            raise ValueError("身份字段不得为空")


@dataclass(frozen=True)
class ToolInvocation:
    """标准化模型工具请求；call_id 只关联模型消息，不代替 request_id。"""

    call_id: str
    name: str
    arguments: JsonObject

    def __post_init__(self) -> None:
        """原生工具请求必须有非空关联 ID、工具名和对象参数。"""
        if not self.call_id or not self.name or not isinstance(self.arguments, dict):
            raise ValueError("工具调用缺少有效关联ID、名称或对象参数")


@dataclass(frozen=True)
class ProviderRequest:
    """内部逻辑请求稳定、attempt 唯一；供应商自行映射原生工具格式。"""

    request_id: str
    attempt_id: str
    model_id: str
    params: JsonObject
    messages: tuple[JsonObject, ...]
    tools: tuple[JsonObject, ...]


@dataclass(frozen=True)
class ProviderResponse:
    """完整原始输出用于审计；只有标准化文本与工具请求进入本座位历史。"""

    text: str = ""
    calls: tuple[ToolInvocation, ...] = ()
    usage: Usage | None = None
    raw: JsonObject = field(default_factory=dict)

    def __post_init__(self) -> None:
        """关联ID须唯一，否则无法安全配对工具结果。"""
        identifiers = [call.call_id for call in self.calls]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("同一响应的工具关联 ID 不得重复")


@dataclass(frozen=True)
class ToolResult:
    """可信工具结果及内部生命周期；response 保持05冻结字段。"""

    response: JsonObject
    outcome: CallOutcome = CallOutcome.SUCCESS
    accepted: bool = False
    terminal: bool = False

    def __post_init__(self) -> None:
        """拒绝不完整的可信结算，避免错误结果留下预算预留。"""
        if not isinstance(self.outcome, CallOutcome):
            raise ValueError("工具结算须包含明确 CallOutcome")
        if type(self.accepted) is not bool or type(self.terminal) is not bool:
            raise ValueError("工具生命周期须为布尔值")
        if not isinstance(self.response, dict):
            raise ValueError("工具 response 须保持 JSON 对象")


class Provider(Protocol):
    """供应商仅完成一次真实尝试；本卡不引入 SDK 或网络。"""

    async def complete(self, request: ProviderRequest) -> ProviderResponse:
        """返回标准化响应；明确的平台失败抛 RetryableProviderError。"""
        ...


class PlayerBoundary(Protocol):
    """可信 T17 接入点；实例须已绑定与 AgentIdentity 相同的局和座位。

    dispatch 不再重复扣预算；prepare 负责 Q016 owner、缓存和预检，
    返回已有/未准入结果时不得执行或收费。所有输出只来自玩家工具投影，
    不得传入 GameState、RefereeView、他座位私有上下文或原始事件。

    Q022：可选 execution_scope() -> AbstractAsyncContextManager[None] 租约覆盖
    prepare/reserve/dispatch/settle。旧边界没有该钩子时使用空上下文；该可选钩子
    不作为 Protocol 的必需成员，保持既有供应商和测试边界兼容。
    """

    async def prepare(self, call: ToolInvocation) -> ToolResult | None:
        """先可信重放/预检；需要真正执行才返回 None。"""
        ...

    async def dispatch(self, call: ToolInvocation) -> ToolResult:
        """执行一次已预留工具；不隐式重新执行失败或计预算。"""
        ...

    async def fault(self, fault: AgentFault) -> None:
        """经冻结 T10 ExecutionContext.fault 边界持久化真实判罚。"""
        ...

    async def suspend(
        self, detail: str, *, cause: Literal["provider_error", "manual"]
    ) -> None:
        """仅目标回合仍开放时持久化 TurnSuspended；已关闭目标须幂等忽略。"""
        ...

    async def resume(self) -> None:
        """持久化已有 TurnResumed；不得覆盖外部暂停。"""
        ...


@dataclass(frozen=True)
class RetryPolicy:
    """有限指数退避；max_attempts 包含第一次执行。"""

    max_attempts: int = 5
    backoff_base_ms: int = 2000
    backoff_max_ms: int = 60000
    respect_deadline: bool = False

    def __post_init__(self) -> None:
        """拒绝无限重试、负延迟和 bool。"""
        values = (self.max_attempts, self.backoff_base_ms, self.backoff_max_ms)
        if any(type(value) is not int or value < 0 for value in values):
            raise ValueError("重试配置须为非负整数")
        if self.max_attempts == 0:
            raise ValueError("至少需要一次真实尝试")

    def delay(self, failed_attempt: int) -> int:
        """返回第几次失败后的退避毫秒，指数封顶。"""
        if type(failed_attempt) is not int or failed_attempt < 1:
            raise ValueError("失败次数须为正整数")
        exponent = min(failed_attempt - 1, self.backoff_max_ms.bit_length())
        return min(
            self.backoff_max_ms,
            self.backoff_base_ms * (1 << exponent),
        )
