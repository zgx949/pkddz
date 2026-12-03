"""仅使用临时账本验证全额保守核销、精确预算、原子持久化与失败封闭。"""

import json
from decimal import Decimal, localcontext

import pytest

from pkddz.server.arena.arena_config import ArenaConfig
from pkddz.server.budget.arena_cost import ArenaBudgetError, ArenaLedger


def test_reconcile_charges_every_reservation_and_preserves_caps_across_restart(
    tmp_path,
):
    config = ArenaConfig(ledger_path=tmp_path / "ledger.json")
    ledger = ArenaLedger(config)
    try:
        ledger.create("first", Decimal("0.50"))
        ledger.reserve("first", "settled")
        ledger.settle("first", "settled", Decimal("0.0396696"))
        ledger.reserve("first", "unknown")
        ledger.create("second", Decimal("0.40"))
        ledger.reserve("second", "another")
        ledger.uncertain()
        before = ledger.committed
        with localcontext() as context:
            context.prec = 2
            ledger.reconcile_conservative()
        assert ledger.spent == before == Decimal("0.6445848")
        assert ledger.game("first") == (2, Decimal("0.3421272"), 0, Decimal("0.50"))
        assert ledger.game("second") == (1, ledger.worst_case, 0, Decimal("0.40"))
        assert not ledger.data.blocked and ledger.reserved == 0
        saved = config.ledger_path.read_bytes()
        ledger.reconcile_conservative()
        assert config.ledger_path.read_bytes() == saved
    finally:
        ledger.close()
    _check_restored(config, before)


def _check_restored(config, before):
    restored = ArenaLedger(config)
    try:
        assert restored.spent == before and restored.reserved == 0
        assert not restored.data.blocked
        assert restored.config.total_cap_usd == Decimal("2.00")
        restored.create("next", Decimal("0.50"))
        restored.reserve("next", "explicit-new-request")
    finally:
        restored.close()


@pytest.mark.parametrize("blocked", [False, True])
def test_reconcile_accepts_reservations_or_block_flag(tmp_path, *, blocked):
    ledger = ArenaLedger(ArenaConfig(ledger_path=tmp_path / "ledger.json"))
    try:
        ledger.create("game", Decimal("0.50"))
        if blocked:
            ledger.uncertain()
        else:
            ledger.reserve("game", "held")
        before = ledger.committed
        ledger.reconcile_conservative()
        assert ledger.spent == before and ledger.reserved == 0
        assert not ledger.data.blocked
    finally:
        ledger.close()


@pytest.mark.parametrize("scope", ["game", "total"])
def test_reconcile_rejects_excess_before_any_memory_or_disk_change(tmp_path, scope):
    ledger = ArenaLedger(ArenaConfig(ledger_path=tmp_path / "ledger.json"))
    try:
        ledger.create("game", Decimal("0.50"))
        ledger.reserve("game", "held")
        ledger.uncertain()
        if scope == "game":
            ledger.data.games["game"].spent = Decimal("0.50")
        else:
            ledger.config = ledger.config.model_copy(
                update={"total_cap_usd": Decimal("0.01")}
            )
        before = ledger.data.model_dump_json()
        saved = ledger.path.read_bytes()
        with pytest.raises(ArenaBudgetError):
            ledger.reconcile_conservative()
        assert ledger.data.model_dump_json() == before
        assert ledger.path.read_bytes() == saved
    finally:
        ledger.close()


def test_reconcile_persistence_failure_retains_unknown_and_blocks(
    tmp_path, monkeypatch
):
    ledger = ArenaLedger(ArenaConfig(ledger_path=tmp_path / "ledger.json"))
    try:
        ledger.create("game", Decimal("0.50"))
        ledger.reserve("game", "held")
        ledger.uncertain()
        saved = ledger.path.read_bytes()
        monkeypatch.setattr(
            "pkddz.server.budget.arena_ledger_file._replace", failed_write
        )
        with pytest.raises(ArenaBudgetError, match="persistence"):
            ledger.reconcile_conservative()
        assert ledger.data.blocked and ledger.spent is None
        assert ledger.reserved == ledger.worst_case
        assert ledger.path.read_bytes() == saved
        assert json.loads(saved)["games"]["game"]["reservations"]
    finally:
        ledger.close()


def test_reconcile_closed_ledger_never_unlocks(tmp_path):
    ledger = ArenaLedger(ArenaConfig(ledger_path=tmp_path / "ledger.json"))
    ledger.uncertain()
    ledger.close()
    with pytest.raises(ArenaBudgetError, match="closed"):
        ledger.reconcile_conservative()
    assert ledger.data.blocked


def failed_write(_path, _content):
    raise OSError("synthetic disk failure")


def test_reconcile_exact_cap_boundary_multiple_attempts_never_resets_budget(tmp_path):
    config = ArenaConfig(
        ledger_path=tmp_path / "ledger.json", total_cap_usd=Decimal("0.50")
    )
    document = {
        "blocked": False,
        "games": {
            "unknown": {
                "cap": "0.30",
                "spent": "0.05",
                "calls": 5,
                "reservations": {"one": "0.10", "two": "0.15"},
            },
            "settled": {"cap": "0.50", "spent": "0.20", "calls": 1},
        },
    }
    config.ledger_path.write_text(json.dumps(document))
    ledger = ArenaLedger(config)
    try:
        assert ledger.data.blocked and ledger.spent is None
        ledger.reconcile_conservative()
        assert ledger.game("unknown") == (5, Decimal("0.30"), 0, Decimal("0.30"))
        assert ledger.game("settled") == (1, Decimal("0.20"), 0, Decimal("0.50"))
        assert ledger.spent == ledger.committed == Decimal("0.50")
        with pytest.raises(ArenaBudgetError, match="budget exhausted"):
            ledger.reserve("settled", "cannot-reset-total-cap")
    finally:
        ledger.close()
