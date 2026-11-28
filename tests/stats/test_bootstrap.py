import pytest

from pkddz.stats.bootstrap import BootstrapConfig, bootstrap_mean


@pytest.mark.parametrize("resamples", [0, 4999, 5000.0, True])
def test_resampling_minimum(resamples):
    with pytest.raises(ValueError, match="至少 5000"):
        BootstrapConfig(resamples=resamples)


@pytest.mark.parametrize("seed", [None, True, "0", 0.0])
def test_seed_must_be_integer(seed):
    with pytest.raises(ValueError, match="seed"):
        BootstrapConfig(seed=seed)


def test_empty_and_single_deal():
    assert bootstrap_mean([]) is None
    interval = bootstrap_mean([6])
    assert (interval.lower, interval.upper) == (1, 1)
    assert interval.seed == 0
    assert interval.resamples == 5000


def test_cluster_resampling_cannot_split_six_games():
    # 牌组分别 +6/-6；局级抽样会错误给出收窄的区间。
    interval = bootstrap_mean([6, -6], BootstrapConfig(seed=9123, resamples=8000))
    assert (interval.lower, interval.upper) == (-1, 1)
    assert interval == bootstrap_mean(
        [-6, 6], BootstrapConfig(seed=9123, resamples=8000)
    )


def test_fixed_seed_and_no_input_mutation():
    totals = [12, -6, 0, 4, -2, 8, 10, 0]
    original = list(totals)
    first = bootstrap_mean(totals, BootstrapConfig(seed=41))
    assert first == bootstrap_mean(totals, BootstrapConfig(seed=41))
    assert first != bootstrap_mean(totals, BootstrapConfig(seed=42))
    assert totals == original


@pytest.mark.parametrize("values", [[True], [1.5], ["6"]])
def test_invalid_deal_total(values):
    with pytest.raises(ValueError, match="整数总分"):
        bootstrap_mean(values)
