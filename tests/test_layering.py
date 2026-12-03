"""分层约束：子包之间只允许按 docs/reference/coding-standards.md §2.2 的方向依赖。

用 AST 扫描每个子包的 import，禁止反向依赖和同层互相依赖。
"""

from __future__ import annotations

import ast
import itertools
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src" / "pkddz"

# 子包 -> 允许依赖的 pkddz 子包集合（不含自身）
ALLOWED: dict[str, set[str]] = {
    "core": set(),
    "store": {"core"},
    "engine": {"core", "store"},
    "stats": {"core", "engine", "store"},
    "agents": {"core", "engine", "store"},
    "tts": set(),
    "show": {"core", "engine", "store", "tts"},
    "tournament": {"core", "engine", "store", "stats", "agents"},
    "server": {
        "core",
        "engine",
        "store",
        "stats",
        "agents",
        "tts",
        "show",
        "tournament",
    },
}


def _module_names(node: ast.AST) -> list[str]:
    """一个 AST 节点导入的绝对模块名；非 import 节点返回空列表。"""
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
        return [node.module]
    return []


def _subpackage(module: str) -> str:
    """`pkddz.core.cards` → `core`；非本项目模块返回空串。"""
    parts = module.split(".")
    if parts[0] != "pkddz" or len(parts) < 2:
        return ""
    return parts[1]


def _imported_subpackages(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    nodes = ast.walk(tree)
    modules = itertools.chain.from_iterable(_module_names(n) for n in nodes)
    return {_subpackage(m) for m in modules} - {""}


def _violations_in(path: Path, pkg: str) -> list[str]:
    forbidden = _imported_subpackages(path) - {pkg} - ALLOWED[pkg]
    rel = path.relative_to(SRC)
    return [f"{rel} -> pkddz.{dep}" for dep in sorted(forbidden)]


@pytest.mark.parametrize("pkg", sorted(ALLOWED))
def test_layering(pkg: str) -> None:
    pkg_dir = SRC / pkg
    assert pkg_dir.is_dir(), f"缺少子包 {pkg}"
    files = sorted(pkg_dir.rglob("*.py"))
    found = itertools.chain.from_iterable(_violations_in(p, pkg) for p in files)
    violations = list(found)
    assert not violations, "分层违规:\n" + "\n".join(violations)


def test_every_subpackage_is_declared() -> None:
    """新增子包必须先在 ALLOWED 中登记依赖关系。"""
    dirs = [p for p in SRC.iterdir() if (p / "__init__.py").is_file()]
    undeclared = sorted(p.name for p in dirs if p.name not in ALLOWED)
    assert not undeclared, f"未登记的子包: {undeclared}"


@pytest.mark.parametrize(
    ("module", "package"),
    [
        ("pkddz.server.showmatch.live.showmatch_driver", "server"),
        ("pkddz.agents.llm.provider_target", "agents"),
        ("pkddz.engine.bidding.bid_state", "engine"),
        ("typing", ""),
    ],
)
def test_deep_modules_belong_to_first_level(module: str, package: str) -> None:
    assert _subpackage(module) == package


@pytest.mark.parametrize(
    ("relative", "forbidden"),
    [
        ("server/showmatch/live/sample.py", "pkddz.unregistered.leaf"),
        ("agents/llm/sample.py", "pkddz.server.providers.gateway_config"),
        ("engine/bidding/sample.py", "pkddz.agents.runtime.base"),
    ],
)
@pytest.mark.parametrize(
    "statement", ["import {module} as leaf", "from {module} import X"]
)
def test_deep_files_reject_forbidden_imports(
    tmp_path, monkeypatch, relative, forbidden, statement
):
    monkeypatch.setattr(sys.modules[__name__], "SRC", tmp_path)
    path = tmp_path / relative
    path.parent.mkdir(parents=True)
    path.write_text(statement.format(module=forbidden) + "\n")
    package = path.relative_to(tmp_path).parts[0]
    assert _violations_in(path, package) == [
        f"{relative} -> {'.'.join(forbidden.split('.')[:2])}"
    ]
