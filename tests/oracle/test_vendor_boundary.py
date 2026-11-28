"""Q-010：第三方豁免仅覆盖精确目录，自有违规样例必须仍被检测。"""

import ast
import asyncio
import json
import sys
import tempfile
import tomllib
from pathlib import Path

import pytest

from code_rules_checker import (
    EXCLUDED_SOURCE_DIRS,
    ROOT,
    all_results,
    is_excluded_source,
)

EXCLUDED = "tests/oracle/vendor/douzero"
ORACLE_ROOT = Path(__file__).parent
BAD_SOURCE = (
    '"""Q-010 temporary first-party violation.。"""\n'
    "values=[value  for group in groups for value in group]\n"
    "print( values )\n"
)
pytestmark = pytest.mark.oracle


def test_ruff_and_ast_exclude_only_the_named_snapshot():
    config = tomllib.loads((ROOT / "pyproject.toml").read_text())
    ruff = config["tool"]["ruff"]
    assert ruff["extend-exclude"] == [EXCLUDED]
    assert "exclude" not in ruff
    assert "exclude" not in ruff["format"]
    assert "exclude" not in ruff["lint"]
    assert [path.relative_to(ROOT).as_posix() for path in EXCLUDED_SOURCE_DIRS] == [
        EXCLUDED
    ]


@pytest.mark.parametrize(
    "relative, expected",
    [
        (f"{EXCLUDED}/env/move_generator.py", True),
        (f"{EXCLUDED}/__init__.py", True),
        ("tests/oracle/vendor/douzero_extra/sample.py", False),
        ("tests/oracle/vendor/other/sample.py", False),
        ("tests/oracle/adapter.py", False),
        ("tests/oracle/test_source.py", False),
        ("src/pkddz/core/movegen.py", False),
    ],
)
def test_ast_boundary_is_exact(relative, *, expected):
    assert is_excluded_source(ROOT / relative) is expected


def test_temporary_first_party_violations_are_detected():
    # 在实际 oracle 目录下建临时样例，避免只测试模拟路径或命中缓存结果。
    with tempfile.TemporaryDirectory(prefix="q010-", dir=ORACLE_ROOT) as directory:
        path = Path(directory) / "first_party.py"
        path.write_text(BAD_SOURCE)
        found, _ = all_results.__wrapped__()
        assert "comprehension" in {item.rule for item in found if item.path == path}
        lint, formatting = asyncio.run(_ruff_results(Path(directory)))
        assert lint[0] == 1
        assert "T201" in {item["code"] for item in json.loads(lint[1])}
        assert formatting[0] == 1
        assert "first_party.py" in formatting[1]


def test_runtime_sources_do_not_import_vendor():
    for path in (ROOT / "src").rglob("*.py"):
        modules = _imported_modules(ast.parse(path.read_text()))
        assert not _has_vendor_import(modules)


def _has_vendor_import(modules: list[str]) -> bool:
    return any("douzero" in name or "oracle.vendor" in name for name in modules)


def _imported_modules(tree: ast.Module) -> list[str]:
    modules = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            modules.append(node.module or "")
        elif isinstance(node, ast.Import):
            modules.extend(_plain_imports(node))
    return modules


def _plain_imports(node: ast.Import) -> list[str]:
    return [alias.name for alias in node.names]


async def _ruff_results(directory: Path) -> tuple:
    lint = await _ruff_command("check", "--output-format=json", str(directory))
    formatting = await _ruff_command("format", "--check", str(directory))
    return lint, formatting


async def _ruff_command(*args: str) -> tuple:
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "ruff",
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=30)
    assert not stderr, stderr.decode()
    return process.returncode, stdout.decode()
