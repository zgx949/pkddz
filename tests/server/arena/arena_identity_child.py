"""双进程费用边界的子进程协议；只把指定领域拒绝视为正常测试结果。"""

import json
import sys
from pathlib import Path

from pkddz.server.arena.arena_config import ArenaConfig
from pkddz.server.budget.arena_cost import ArenaBudgetError, ArenaLedger


def emit(value):
    """发送完整一行结构化事实，不把异常崩溃当成功。"""
    sys.stdout.write(json.dumps(value) + "\n")
    sys.stdout.flush()


def main():
    """保留 ready/go 编排；构造或准入只捕获明确的 ownership 拒绝。"""
    try:
        ledger = ArenaLedger(ArenaConfig(ledger_path=Path(sys.argv[1])))
    except ArenaBudgetError as error:
        if str(error) != "Arena ledger ownership unavailable":
            raise
        emit({"phase": "open", "admitted": False, "amount": "0", "reason": str(error)})
        return
    try:
        emit({"phase": "ready"})
        if sys.stdin.readline() != "go\n":
            raise ValueError("Unexpected child control input")
        ledger.reserve("same-game", "second-process")
        emit(
            {
                "phase": "reserve",
                "admitted": True,
                "amount": str(ledger.worst_case),
                "spent": str(ledger.spent),
                "reserved": str(ledger.reserved),
                "committed": str(ledger.committed),
            }
        )
    finally:
        ledger.close()


if __name__ == "__main__":
    main()
