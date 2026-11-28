"""T-04 的 20 张压力手牌验收：整次合法动作生成的墙钟时间 ≤50ms。"""

from time import perf_counter_ns

import pytest

from pkddz.core import CountVec, Move, RulesConfig, classify, legal_moves, parse

# 从 seed=20261128 的 1825 个 20 张局面中选取密集候选及观测最慢局面，
# 覆盖连续三张、炸弹、重复单翅膀、多对翅膀和王。不是稀疏随机手牌的捷径。
STRESS_HANDS = [
    "333444555666789TJQKA",
    "333444555666789TJQXD",
    "333344445555666789XD",
    "33334444555666789TXD",
    "33334444555566667777",
    "3334445556667778889T",
    "333444555666778899TT",
    "33344455566677789TJQ",
    "33445678TJQQAAAA2222",
    "33334445678JJQKKA2XD",
]
CONFIGURATIONS = [
    pytest.param(RulesConfig(), id="default"),
    pytest.param(
        RulesConfig(
            kicker_same_rank_as_main=True,
            plane_wings_allow_bomb_cards=True,
            allow_rocket_as_pair_kicker=True,
        ),
        id="relaxed",
    ),
]
REPETITIONS = 20
MAX_MILLISECONDS = 50


def _timed_call(
    hand: CountVec, prev: Move | None, cfg: RulesConfig
) -> tuple[float, int]:
    start = perf_counter_ns()
    moves = legal_moves(hand, prev, cfg)
    elapsed = (perf_counter_ns() - start) / 1_000_000
    return elapsed, len(moves)


@pytest.mark.perf
@pytest.mark.parametrize("hand_text", STRESS_HANDS)
@pytest.mark.parametrize("cfg", CONFIGURATIONS)
@pytest.mark.parametrize(
    "previous", [None, "33344456", "2222"], ids=["lead", "plane", "bomb"]
)
def test_worst_twenty_card_positions(hand_text, cfg, previous, record_property):
    hand = parse(hand_text)
    assert sum(hand) == 20
    prev = None
    if previous is not None:
        prev = classify(parse(previous), cfg)
        assert prev is not None
    # 不预热、不关闭 GC、不缓存结果：包括第一次调用，测量完整返回列表的成本。
    samples = [_timed_call(hand, prev, cfg) for _ in range(REPETITIONS)]
    elapsed = [milliseconds for milliseconds, _ in samples]
    record_property("hand", hand_text)
    record_property("previous", previous)
    record_property("rules", str(cfg))
    record_property("calls", REPETITIONS)
    record_property("actions", samples[0][1])
    record_property("max_ms", max(elapsed))
    record_property("min_ms", min(elapsed))
    assert len({count for _, count in samples}) == 1
    assert max(elapsed) <= MAX_MILLISECONDS, (hand_text, previous, cfg, elapsed)
