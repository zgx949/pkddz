"""stats 层的不可变输入、诊断及榜单值；不执行 IO。"""

from dataclasses import dataclass

from pkddz.engine import Event
from pkddz.stats.bootstrap import BootstrapConfig, ConfidenceInterval
from pkddz.store import GameRecord, LlmCall

type DealKey = tuple[str, str]


class StatsError(ValueError):
    """重复、矛盾或无效持久化事实，禁止继续生成排名。"""


@dataclass(frozen=True)
class GameSnapshot:
    """调用方一次性读取的局元数据、完整类型化事件和调用日志快照。"""

    game: GameRecord
    events: tuple[Event, ...]
    calls: tuple[LlmCall, ...] = ()


@dataclass(frozen=True, order=True)
class Diagnostic:
    """可稳定排序的排除或缺失证据诊断；不包含秘密及玩家请求内容。"""

    code: str
    track_id: str
    deal_id: str
    detail: str


@dataclass(frozen=True)
class WinRate:
    """胜率及其分母；没有样本时 rate 为 None。"""

    wins: int
    games: int
    rate: float | None


@dataclass(frozen=True)
class TeammateRate:
    """与指定队友共同担任农民的胜率。"""

    teammate_id: str
    result: WinRate


@dataclass(frozen=True)
class RecordedUsage:
    """冻结 LlmCall 标量的账面合计，不能证明 exact usage/费用完整性。

    无记录时合计为 None；旧记录保留账面标量，显式未定价费用为 None。
    complete 恒为 False。
    现有 store 没有冻结的完整性证据，不能把兼容零值当作已知实际零费用。
    """

    calls: int
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: float | None
    complete: bool = False
    exact_cost_usd: None = None


@dataclass(frozen=True)
class AgentScore:
    """完整牌组内的正式积分、角色胜率、责任判负、决策与账面资源。"""

    agent_id: str
    total_score: int
    games: int
    mean_score: float | None
    landlord: WinRate
    farmers: tuple[TeammateRate, ...]
    completed_deals: int
    forfeits: int
    decisions: int
    average_decision_ms: float | None
    usage: RecordedUsage
    confidence: ConfidenceInterval | None


@dataclass(frozen=True)
class Scoreboard:
    """单赛道或与指定赛道共同完整牌组上的稳定榜单。"""

    track_id: str
    compare_with: str | None
    included_deals: tuple[DealKey, ...]
    rows: tuple[AgentScore, ...]
    diagnostics: tuple[Diagnostic, ...]
    bootstrap: BootstrapConfig
