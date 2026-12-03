"""T-10 的可信调用边界数据；不是玩家工具参数，不实现 T-11 预算机制。"""

from dataclasses import dataclass
from typing import Literal

from pkddz.engine.budget import TurnBudget
from pkddz.engine.events import Budget, FrozenJson, Seat
from pkddz.store import JsonObject

type FaultCause = Literal["timeout", "tool_budget", "no_submit"]


class GameBoundaryError(ValueError):
    """尚无有效回合、暂停或可信上下文不合法；由调用边界处理，不造 wire 原因。"""


@dataclass(frozen=True)
class ExecutionContext:
    """注入 UTC/比赛时钟和真实预算；fault 由可信边界归责，不接受玩家提供。

    snapshot 回调在回合关闭时提供新回合预算/截止点，在回合打开时提供当前预算。
    fault 表示边界已确认的超时/工具耗尽/无提交；平台故障不应转换为 fault。
    T-10 不 reserve/commit/rollback，也不读取时钟或推断供应商重试。
    """

    ts: str
    game_clock_ms: int
    deadline_ms: int
    budget: Budget
    fault: FaultCause | None = None
    account: TurnBudget | None = None

    def __post_init__(self) -> None:
        """Q022：账户仅为内存身份见证，不是 wire/事件字段。"""
        if self.account is not None and not isinstance(self.account, TurnBudget):
            raise GameBoundaryError("可信账户见证必须是 TurnBudget")


@dataclass(frozen=True)
class Presentation:
    """只写入 ActionPlayed 的可选演出数据；不参与规则或玩家观测。"""

    taunt: str | None = None
    emotion: str | None = None
    reason: str | None = None


@dataclass(frozen=True)
class SubmissionResult:
    """首次冻结工具响应及内部重复标记；duplicate 不添加进工具 JSON。

    response 是独立返回容器，调用方修改不会修改持久缓存；后续适配层负责
    05 所述 DUPLICATE 的最终外部映射，本卡不擅自命名新 wire 字段。
    """

    response: JsonObject
    duplicate: bool = False


@dataclass(frozen=True)
class ToolCall:
    """已准入的非提交工具调用事实；seat 来自可信会话，args 不作身份凭证。"""

    seat: Seat
    tool: str
    args: FrozenJson
    ok: bool
    ms: int
