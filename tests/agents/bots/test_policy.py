import pytest

from pkddz.agents.bots import FaultConfig, faulty_bot, greedy_bot, random_bot
from pkddz.core import RulesConfig, classify, legal_moves, parse


def index_last(size):
    return size - 1


@pytest.mark.parametrize("previous", [None, "33", "XD"])
def test_random_only_returns_injected_legal_action(previous):
    rules = RulesConfig()
    prev = None
    if previous is not None:
        prev = classify(parse(previous), rules)
    moves = tuple(legal_moves(parse("334456789TXD"), prev, rules))
    assert random_bot(moves, index_last).text == moves[-1].text
    for index in range(len(moves)):
        assert (
            random_bot(moves, lambda size, index=index: index % size).text
            == moves[index].text
        )


@pytest.mark.parametrize("previous,expected", [(None, "3"), ("3", "4"), ("XD", "PASS")])
def test_greedy_fixed_order(previous, expected):
    rules = RulesConfig()
    prev = None
    if previous is not None:
        prev = classify(parse(previous), rules)
    moves = tuple(legal_moves(parse("334455"), prev, rules))
    assert greedy_bot(moves).text == expected


@pytest.mark.parametrize("index", [-1, 999, True])
def test_invalid_injected_index_is_rejected(index):
    moves = tuple(legal_moves(parse("3"), None, RulesConfig()))
    with pytest.raises(ValueError, match="非法索引"):
        random_bot(moves, lambda _size: index)


def test_fault_config_and_empty_moves():
    decision = faulty_bot(FaultConfig("NOT_A_CARD", 120001))
    assert decision.text == "NOT_A_CARD"
    assert decision.delay_ms == 120001
    with pytest.raises(ValueError):
        FaultConfig(delay_ms=-1)
    with pytest.raises(ValueError):
        random_bot(())
    with pytest.raises(ValueError):
        greedy_bot(())
