"""自定义代码规则的测试入口（docs/reference/coding-standards.md §2.3、§3）。

检查逻辑在 tests/code_rules_checker.py，本文件只做两件事：
1. 全仓扫描：src/ 与 tests/ 必须零违规，豁免数量受限；
2. 检查器自测：每条规则既能抓到违规样例，也不误报合规样例。
"""

from __future__ import annotations

import ast
import collections

import pytest

from code_rules_checker import (
    MAX_EXEMPT_PER_FILE,
    MAX_FUNC_LINES,
    ROOT,
    RULES,
    SRC,
    _private_imports,
    all_results,
    cyclic_modules,
    private_import_violation,
    rules_in,
)

# ---------------------------------------------------------------------------
# 全仓扫描
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("rule", RULES)
def test_repo_obeys_rule(rule: str) -> None:
    """每条规则单独成一个用例，失败时直接看到是哪条规则被违反。"""
    real, _exempt = all_results()
    offending = [str(v) for v in real if v.rule == rule]
    assert not offending, "\n".join(offending)


def test_exemptions_are_rare() -> None:
    """豁免是例外不是常态：每个文件至多 MAX_EXEMPT_PER_FILE 处。"""
    _real, exempt = all_results()
    per_file = collections.Counter(v.path for v in exempt)
    too_many = [str(p) for p, n in per_file.items() if n > MAX_EXEMPT_PER_FILE]
    assert not too_many, "\n".join(too_many)


def test_repo_has_no_rule_exemptions() -> None:
    _real, exempt = all_results()
    assert not exempt


# ---------------------------------------------------------------------------
# 检查器自测：控制流类规则
# ---------------------------------------------------------------------------

NESTED_FOR = "for a in x:\n    for b in a:\n        pass\n"
LOOP_WITH_COMP = "for a in x:\n    ys = [b for b in a]\n"
EXTRACTED_LOOP = "def f(a):\n    for b in a:\n        pass\n\n\nfor a in x:\n    f(a)\n"
DEEP_NESTING = (
    "def f(x):\n"
    "    if x:\n"
    "        with x:\n"
    "            try:\n"
    "                if x:\n"
    "                    pass\n"
    "            except E:\n"
    "                pass\n"
)
ELIF_CHAIN = (
    "def f(x):\n"
    "    if x:\n"
    "        pass\n"
    "    elif y:\n"
    "        pass\n"
    "    elif z:\n"
    "        if a:\n"
    "            if b:\n"
    "                pass\n"
)
DEEP_ELSE = (
    "def f(x):\n"
    "    if x:\n"
    "        pass\n"
    "    else:\n"
    "        if a:\n"
    "            if b:\n"
    "                if c:\n"
    "                    pass\n"
)

VIOLATING_SAMPLES = [
    (NESTED_FOR, "nested_loop"),
    (LOOP_WITH_COMP, "nested_loop"),
    ("ys = [a for a in x for b in a]\n", "comprehension"),
    ("ys = [a for a in x if a if b]\n", "comprehension"),
    ("y = 1 if x else 2\n", "ternary"),
    (DEEP_NESTING, "nesting"),
    (DEEP_ELSE, "nesting"),
    ("def f():\n    global x\n", "global"),
    ("def f():\n    import os\n", "inner_import"),
]

CLEAN_SAMPLES = [
    EXTRACTED_LOOP,
    ELIF_CHAIN,
    "ys = [a for a in x if a]\n",
    "import os\n",
]


@pytest.mark.parametrize(("source", "rule"), VIOLATING_SAMPLES)
def test_checker_catches(source: str, rule: str) -> None:
    """违规样例必须命中对应规则。"""
    assert rule in rules_in(source)


@pytest.mark.parametrize("source", CLEAN_SAMPLES)
def test_checker_allows(source: str) -> None:
    """合规样例不得命中任何规则（防止误报逼人写别扭代码）。"""
    assert rules_in(source) == set()


def test_checker_func_length() -> None:
    """函数体恰好上限不报，超过一行就报。"""
    at_limit = "def f():\n" + "    x = 1\n" * MAX_FUNC_LINES
    over_limit = at_limit + "    x = 1\n"
    assert "func_length" not in rules_in(at_limit)
    assert "func_length" in rules_in(over_limit)


# ---------------------------------------------------------------------------
# 检查器自测：跨包导入与循环依赖
# ---------------------------------------------------------------------------


def _import_node(source: str) -> ast.Import | ast.ImportFrom:
    node = ast.parse(source).body[0]
    assert isinstance(node, ast.Import | ast.ImportFrom)
    return node


@pytest.mark.parametrize(
    ("source", "is_violation"),
    [
        ("from pkddz.core import Card", False),
        ("from pkddz.core.cards import Card", True),
        ("from pkddz.core import _helper", True),
        ("from pkddz.engine.state import State", False),
        ("from typing import Any", False),
        ("import pkddz.core", False),
        ("import pkddz.core as public_core", False),
        ("import pkddz.core.cards", True),
        ("import pkddz.core.cards as cards", True),
        ("import typing, pkddz.core.cards as cards", True),
        ("import pkddz.engine.bidding.bid_state as state", False),
        ("from pkddz.engine.bidding import bid_state", False),
        ("import typing", False),
    ],
)
def test_private_import_rule(source: str, *, is_violation: bool) -> None:
    """站在 engine 包内看：跨包只能导入对方 __init__ 的公开名，包内随意。"""
    path = SRC / "engine" / "sample.py"
    result = private_import_violation(path, _import_node(source))
    assert (result is not None) == is_violation


@pytest.mark.parametrize(
    "source",
    [
        "import pkddz.core.cards as cards",
        "from pkddz.core import _helper",
        "if TYPE_CHECKING:\n    import pkddz.core.cards as cards",
        "if TYPE_CHECKING:\n    from pkddz.core.cards import Card",
    ],
)
def test_private_import_scan_checks_aliases_and_type_branches(source: str) -> None:
    path = SRC / "agents" / "llm" / "sample.py"
    found = _private_imports(path, ast.parse(source))
    assert len(found) == 1
    assert found[0].rule == "private_import"


def test_cycle_detection() -> None:
    """a ↔ b 构成环被检出；单向依赖不报。"""
    graph = {"a": {"b"}, "b": {"a"}, "c": {"a"}, "d": set()}
    assert {"a", "b"} <= cyclic_modules(graph)
    assert "d" not in cyclic_modules(graph)
    assert cyclic_modules({"x": {"y"}, "y": set()}) == set()


def test_root_points_at_repo() -> None:
    """防止检查器因路径算错而“扫了个寂寞”。"""
    assert (ROOT / "pyproject.toml").is_file()
    assert any(SRC.rglob("*.py"))
