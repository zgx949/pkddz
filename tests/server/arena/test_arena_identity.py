import asyncio
import json
import os
import sys
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import pytest

from pkddz.server.arena.arena_config import ArenaConfig
from pkddz.server.budget.arena_cost import ArenaBudgetError, ArenaLedger


async def _child(path):
    names = (
        "PATH",
        "HOME",
        "TMPDIR",
        "PYTHONPATH",
        "PYTHONDONTWRITEBYTECODE",
        "ARENA_REVIEW_ROOT",
        "LANG",
    )
    environment = {name: os.environ[name] for name in names if name in os.environ}
    return await asyncio.create_subprocess_exec(
        sys.executable,
        str(Path(__file__).with_name("arena_identity_child.py")),
        str(path),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=environment,
    )


def _history(owner):
    for index in range(6):
        game = f"previous-{index}"
        owner.create(game, Decimal("0.50"))
        owner.reserve(game, game)
        amount = owner.worst_case
        if index == 5:
            amount = Decimal("0.1")
        owner.settle(game, game, amount)


@pytest.mark.parametrize("different_games", [False, True])
async def test_replaced_sidecar_rejects_both_owners_without_erasing_facts(
    tmp_path, *, different_games
):
    config = ArenaConfig(ledger_path=tmp_path / "ledger.json")
    owner = ArenaLedger(config)
    try:
        game = "same-game"
        if different_games:
            _history(owner)
            game = "first-game"
            owner.create(game, Decimal("0.50"))
        owner.create("same-game", Decimal("0.50"))
        before = config.ledger_path.read_bytes()
        lock = config.ledger_path.with_name("ledger.json.lock")
        original = lock.stat()
        lock.rename(tmp_path / "retired.lock")
        second = await _race(owner, config.ledger_path, game)
        replacement = lock.stat()
        assert original.st_ino != replacement.st_ino
        assert original.st_nlink == replacement.st_nlink == 1
        assert config.ledger_path.read_bytes() == before
        _receipt(owner, different_games, second, before)
        with pytest.raises(ArenaBudgetError, match="identity unavailable"):
            owner.reserve(game, "invalid-owner-must-stay-fenced")
    finally:
        owner.close()


def _receipt(owner, different_games, second, before):
    facts = json.loads(before)
    spent = sum(
        (Fraction(item["spent"]) for item in facts["games"].values()), Fraction(0)
    )
    receipt = {
        "different_games": different_games,
        "first_admitted": False,
        "first_amount": "0",
        "second": second,
        "spent": str(spent),
        "reserved": str(owner.reserved),
        "combined_committed": str(spent),
        "hypothetical_dual_authorization": str(spent + Fraction(owner.worst_case) * 2),
        "game_cap": "0.50",
        "total_cap": "2.00",
        "facts": facts,
    }
    sys.stdout.write(json.dumps(receipt) + "\n")
    assert spent <= Fraction(owner.config.total_cap_usd)
    assert not second["admitted"] and owner.data.blocked


async def _race(owner, path, game):
    child = await _child(path)
    try:
        opening = json.loads(await child.stdout.readline())
        assert opening == {
            "phase": "open",
            "admitted": False,
            "amount": "0",
            "reason": "Arena ledger ownership unavailable",
        }
        with pytest.raises(ArenaBudgetError, match="identity unavailable"):
            owner.reserve(game, "first-process")
        output, error = await asyncio.wait_for(child.communicate(b"go\n"), 10)
        assert child.returncode == 0 and output == b"" and error == b""
        return opening
    finally:
        if child.returncode is None:
            child.kill()
            await child.communicate()


async def test_normal_atomic_replacements_and_fresh_process_are_admitted(tmp_path):
    config = ArenaConfig(ledger_path=tmp_path / "ledger.json")
    owner = ArenaLedger(config)
    owner.create("same-game", Decimal("0.50"))
    original = config.ledger_path.stat().st_ino
    owner.reserve("same-game", "first")
    reserved_inode = config.ledger_path.stat().st_ino
    assert reserved_inode != original
    owner.settle("same-game", "first", Decimal("0.0001"))
    assert config.ledger_path.stat().st_ino != reserved_inode
    owner.close()
    child = await _child(config.ledger_path)
    try:
        assert json.loads(await child.stdout.readline()) == {"phase": "ready"}
        output, error = await asyncio.wait_for(child.communicate(b"go\n"), 10)
        assert child.returncode == 0 and error == b""
        result = json.loads(output)
        assert result["admitted"] and result["amount"] == "0.3024576"
        assert result["spent"] == "0.0001" and result["reserved"] == "0.3024576"
        assert result["committed"] == "0.3025576"
    finally:
        if child.returncode is None:
            child.kill()
            await child.communicate()


@pytest.mark.parametrize("changed", ["ledger", "directory", "contents"])
def test_unexpected_identity_change_fences_before_any_new_reservation(
    tmp_path, changed
):
    parent = tmp_path / "controlled"
    parent.mkdir()
    path = parent / "ledger.json"
    owner = ArenaLedger(ArenaConfig(ledger_path=path))
    try:
        owner.create("game", Decimal("0.50"))
        owner.reserve("game", "retained")
        original = path.read_bytes()
        if changed == "ledger":
            path.rename(parent / "retired.json")
            path.write_bytes(original)
        elif changed == "directory":
            parent.rename(tmp_path / "retired-directory")
            parent.mkdir()
            path.write_bytes(original)
        else:
            path.write_bytes(original + b" ")
        after_attack = path.read_bytes()
        with pytest.raises(ArenaBudgetError, match="identity unavailable"):
            owner.reserve("game", "must-not-send")
        assert owner.reserved == Decimal("0.3024576")
        assert path.read_bytes() == after_attack and owner.data.blocked
    finally:
        owner.close()
