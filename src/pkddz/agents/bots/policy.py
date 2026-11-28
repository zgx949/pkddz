"""只接收玩家可见动作的测试策略；不接触引擎全知状态。"""

import secrets
from collections.abc import Callable
from dataclasses import dataclass

from pkddz.core import Move, PatternKind


@dataclass(frozen=True)
class Decision:
    """提交文本及可注入等待毫秒；等待由驱动边界执行。"""

    text: str
    delay_ms: int = 0

    def __post_init__(self) -> None:
        """拒绝无效延迟，避免把策略数据误作倒退的可信时钟。"""
        if type(self.delay_ms) is not int or self.delay_ms < 0:
            raise ValueError("delay_ms 必须为非负整数")


def random_bot(
    moves: tuple[Move, ...], choose: Callable[[int], int] = secrets.randbelow
) -> Decision:
    """从合法动作等概率选择；测试可注入有限索引选择器。

    空集合或越界选择抛 ValueError，不允许 Python 负索引悄悄选末项。
    """
    if not moves:
        raise ValueError("需要至少一个合法动作")
    index = choose(len(moves))
    if type(index) is not int or not 0 <= index < len(moves):
        raise ValueError("随机源返回非法索引")
    return Decision(moves[index].text)


def greedy_bot(moves: tuple[Move, ...]) -> Decision:
    """按 core 固定顺序取首个非 PASS；无可压动作才 PASS。

    首出合法集合没有 PASS，因而首出同样取固定顺序最小动作。
    """
    if not moves:
        raise ValueError("需要至少一个合法动作")
    for move in moves:
        if move.kind != PatternKind.PASS:
            return Decision(move.text)
    return Decision(moves[0].text)


@dataclass(frozen=True)
class FaultConfig:
    """显式非法文本/等待配置；不偷偷睡眠或伪造引擎结果。"""

    text: str = "INVALID"
    delay_ms: int = 0

    def __post_init__(self) -> None:
        """拒绝负数、布尔值或非整数延迟。"""
        if type(self.delay_ms) is not int or self.delay_ms < 0:
            raise ValueError("delay_ms 必须为非负整数")


def faulty_bot(config: FaultConfig) -> Decision:
    """返回配置故障，非法/超时判罚仍由真实引擎及预算决定。"""
    return Decision(config.text, config.delay_ms)
