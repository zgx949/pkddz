"""stats 层的纯牌组 bootstrap；不读取时钟或使用全局随机状态。"""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from hashlib import sha256

MIN_RESAMPLES = 5000
GAMES_PER_DEAL = 6
_HASH_SPACE = 1 << 256
_PERCENTILE_PARTS = 40


@dataclass(frozen=True)
class BootstrapConfig:
    """重采样次数和固定整数种子；次数不足 5000 或类型错误抛 ValueError。"""

    seed: int = 0
    resamples: int = MIN_RESAMPLES

    def __post_init__(self) -> None:
        """拒绝 bool、非整数种子及不满足 FR-STAT-04 的次数。"""
        if type(self.seed) is not int:
            raise ValueError("bootstrap seed 必须是整数")
        if type(self.resamples) is not int or self.resamples < MIN_RESAMPLES:
            raise ValueError("bootstrap resamples 必须是至少 5000 的整数")


@dataclass(frozen=True)
class ConfidenceInterval:
    """局均正式分的 95% percentile 区间及可复现参数。"""

    lower: float
    upper: float
    seed: int
    resamples: int


DEFAULT_BOOTSTRAP = BootstrapConfig()


def bootstrap_mean(
    deal_totals: Sequence[int], config: BootstrapConfig = DEFAULT_BOOTSTRAP
) -> ConfidenceInterval | None:
    """对完整六局牌组的总分重采样，返回局均分 95% 区间。

    每次抽取原牌组数个牌组（有放回），绝不拆开六局。空输入返回 None；
    非整数总分抛 ValueError。先排序使同一组数据的排列不影响结果。
    使用 SHA-256 计数流及拒绝采样产生无模偏差索引，不依赖 Python RNG 版本。
    """
    if any(type(total) is not int for total in deal_totals):
        raise ValueError("每个 bootstrap 输入必须是六局牌组的整数总分")
    if not deal_totals:
        return None
    totals = tuple(sorted(deal_totals))
    indices = _indices(config.seed, len(totals))
    samples = [_replicate(totals, indices) for _ in range(config.resamples)]
    samples.sort()
    return ConfidenceInterval(
        _percentile(samples, 1),
        _percentile(samples, _PERCENTILE_PARTS - 1),
        config.seed,
        config.resamples,
    )


def _indices(seed: int, size: int) -> Iterator[int]:
    # FR-STAT-04：哈希计数流只用于可复现重采样，不用于任何安全凭证。
    limit = _HASH_SPACE - _HASH_SPACE % size
    counter = 0
    while True:
        digest = sha256(f"pkddz-bootstrap-v1:{seed}:{counter}".encode()).digest()
        counter += 1
        value = int.from_bytes(digest, "big")
        if value < limit:
            yield value % size


def _replicate(totals: tuple[int, ...], indices: Iterator[int]) -> float:
    total = sum(totals[next(indices)] for _ in totals)
    return total / (len(totals) * GAMES_PER_DEAL)


def _percentile(samples: list[float], numerator: int) -> float:
    # inclusive 线性插值：下标 (n-1)*p；相同端点保持原值，避免浮点越界。
    lower, remainder = divmod((len(samples) - 1) * numerator, _PERCENTILE_PARTS)
    return (
        samples[lower]
        + (samples[lower + 1] - samples[lower]) * remainder / _PERCENTILE_PARTS
    )
