"""测试边界：点数编码与官方独立子进程，保留原始输出供逐项审计。"""

import asyncio
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import chain, repeat
from pathlib import Path

from oracle.snapshot import verify_snapshot

ENV_RANKS = (*range(3, 15), 17, 20, 30)
ROOT = Path(__file__).parent


@dataclass(frozen=True)
class Position:
    """一个剩余手牌与上一非 PASS 动作组成的点数局面。"""

    hand: tuple[int, ...]
    previous: tuple[int, ...] = ()


def counts(cards: Sequence[int]) -> tuple[int, ...]:
    """将 DouZero 数字点数转为固定 15 维向量；不调用项目编码函数。"""
    if any(rank not in ENV_RANKS for rank in cards):
        raise ValueError("Unknown DouZero rank")
    return tuple(cards.count(rank) for rank in ENV_RANKS)


def evaluate(positions: Sequence[Position]) -> list[dict]:
    """批量执行官方 GameEnv 及原始生成器；子进程错误直接失败。"""
    verify_snapshot(ROOT / "vendor")
    request = "".join(_request(position) for position in positions)
    output = asyncio.run(_run_official(request))
    return [json.loads(line) for line in output.splitlines()]


def _request(position: Position) -> str:
    return json.dumps([position.hand, position.previous]) + "\n"


def recheck(position: Position, candidates: set, *, defect_probe: bool = False) -> dict:
    """只对差异候选另启固定上游，重新执行 detector/selector 及原始 GameEnv。"""
    verify_snapshot(ROOT / "vendor")
    request = {
        "hand": position.hand,
        "previous": position.previous,
        "candidates": [_cards(action) for action in candidates],
    }
    if defect_probe:
        request["defect_probe"] = True
    return json.loads(asyncio.run(_run_official(json.dumps(request) + "\n")))


def _cards(action: tuple[int, ...]) -> list[int]:
    groups = (
        repeat(rank, count) for rank, count in zip(ENV_RANKS, action, strict=True)
    )
    return list(chain.from_iterable(groups))


async def _run_official(request: str) -> str:
    # 不使用 shell；只启动仓库内固定脚本，不继承凭证环境变量。
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        str(ROOT / "upstream.py"),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env={"PYTHONPATH": str(ROOT / "vendor")},
    )
    stdout, stderr = await asyncio.wait_for(
        process.communicate(request.encode()), timeout=180
    )
    if process.returncode:
        raise RuntimeError(f"DouZero subprocess failed: {stderr.decode()}")
    return stdout.decode()
