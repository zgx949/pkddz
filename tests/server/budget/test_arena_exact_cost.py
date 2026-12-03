from decimal import Decimal, localcontext
from fractions import Fraction

import pytest

from pkddz.server.arena.arena_config import ArenaConfig
from pkddz.server.budget.arena_cost import ArenaBudgetError, ArenaLedger


def _config(tmp_path):
    return ArenaConfig(
        ledger_path=tmp_path / "precise.json",
        context_tokens=1,
        max_tokens=1,
        input_price_per_m_usd=Decimal("0.10000000000000000000000000001"),
        output_price_per_m_usd=Decimal("0.1"),
    )


def test_reservation_and_many_settlements_ignore_ambient_decimal_rounding(tmp_path):
    config = _config(tmp_path)
    expected = (
        Fraction(config.input_price_per_m_usd) + Fraction(config.output_price_per_m_usd)
    ) / 1_000_000
    ledger = ArenaLedger(config)
    try:
        ledger.create("game", Decimal("0.50"))
        with localcontext() as context:
            context.prec = 4
            for index in range(15):
                ledger.reserve("game", str(index))
                assert Fraction(ledger.reserved) == expected
                ledger.settle("game", str(index), ledger.worst_case)
            assert Fraction(ledger.spent) == expected * 15
            assert Fraction(ledger.committed) == expected * 15
    finally:
        ledger.close()
    restored = ArenaLedger(config)
    try:
        assert Fraction(restored.spent) == expected * 15
        assert Fraction(restored.game("game")[1]) == expected * 15
        assert restored.reserved == 0 and not restored.data.blocked
    finally:
        restored.close()


def test_exact_game_cap_equality_accepts_and_next_reservation_refuses(tmp_path):
    ledger = ArenaLedger(_config(tmp_path))
    try:
        cap = ledger.worst_case
        ledger.create("game", cap)
        ledger.reserve("game", "equal")
        assert ledger.reserved == cap
        ledger.settle("game", "equal", cap)
        assert ledger.game("game")[1] == cap
        with pytest.raises(ArenaBudgetError, match="budget exhausted"):
            ledger.reserve("game", "exceeds")
    finally:
        ledger.close()


def test_exact_total_cap_and_one_unit_below_reservation(tmp_path):
    config = ArenaConfig(
        ledger_path=tmp_path / "total.json",
        context_tokens=1,
        max_tokens=1,
        input_price_per_m_usd=Decimal("250000"),
        output_price_per_m_usd=Decimal("250000"),
    )
    ledger = ArenaLedger(config)
    try:
        for index in range(4):
            game = str(index)
            ledger.create(game, Decimal("0.50"))
            ledger.reserve(game, game)
            ledger.settle(game, game, Decimal("0.50"))
        assert ledger.spent == config.total_cap_usd == Decimal("2.00")
        ledger.create("blocked", Decimal("0.50"))
        with pytest.raises(ArenaBudgetError, match="budget exhausted"):
            ledger.reserve("blocked", "past-total-equality")
    finally:
        ledger.close()
    precise = ArenaLedger(_config(tmp_path))
    try:
        precise.create("below", Decimal("0.00000020000000000000000000000000000"))
        with pytest.raises(ArenaBudgetError, match="budget exhausted"):
            precise.reserve("below", "under-by-one-finite-unit")
        assert precise.reserved == 0
    finally:
        precise.close()
