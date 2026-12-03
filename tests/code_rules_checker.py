"""自定义代码规则检查器（docs/reference/coding-standards.md §2.3、§3）。

ruff 覆盖不到的规则在这里用 AST 实现，对 src/ 与 tests/ 全量执行：

- nested_loop：循环（含推导式）内不得再出现循环，内层须抽成具名函数；
- comprehension：推导式只允许一个 for、最多一个 if；
- ternary：禁止三目表达式；
- nesting：函数内语句块嵌套不超过 3 层（elif 链视为同一层）；
- func_length：函数体不超过 40 行（不含 docstring）；
- file_length：文件不超过 400 行；
- global：禁止 global / nonlocal；
- inner_import：禁止函数内 import；
- private_import：src 中跨包只能导入对方 __init__ 的公开接口；
- import_cycle：src 内模块级 import 图必须无环。

豁免：在违规行写 `# rule-exempt: 规则名 理由`，每个文件至多 1 处。
本模块只提供检查逻辑，测试入口见 tests/test_code_rules.py。
"""

from __future__ import annotations

import ast
import functools
import itertools
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "pkddz"
SCAN_DIRS = (ROOT / "src", ROOT / "tests")
# Q-010：与 ruff extend-exclude 保持同一具名第三方目录。
EXCLUDED_SOURCE_DIRS = (ROOT / "tests" / "oracle" / "vendor" / "douzero",)

MAX_NESTING = 3
MAX_FUNC_LINES = 40
MAX_FILE_LINES = 400
MAX_EXEMPT_PER_FILE = 1
EXEMPT_RE = re.compile(r"#\s*rule-exempt:\s*(\w+)\s+\S")

LOOP_NODES = (ast.For, ast.AsyncFor, ast.While)
COMP_NODES = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
FUNC_NODES = (ast.FunctionDef, ast.AsyncFunctionDef)
BLOCK_NODES = (ast.With, ast.AsyncWith, ast.Try, ast.TryStar, ast.Match)
IMPORT_NODES = (ast.Import, ast.ImportFrom)

RULES = (
    "nested_loop",
    "comprehension",
    "ternary",
    "nesting",
    "func_length",
    "file_length",
    "global",
    "inner_import",
    "private_import",
    "import_cycle",
)

Handler = Callable[[ast.AST], None]


@dataclass(frozen=True)
class Violation:
    """一条规则违规。"""

    path: Path
    line: int
    rule: str
    message: str

    def __str__(self) -> str:
        """输出 `相对路径:行号 [规则] 说明`，便于点击跳转。"""
        rel = self.path.relative_to(ROOT)
        return f"{rel}:{self.line} [{self.rule}] {self.message}"


class RuleVisitor(ast.NodeVisitor):
    """一次遍历检查全部控制流类规则。

    loop_depth：当前位于几层循环/推导式之内；
    block_depth：当前函数内语句块的嵌套层数。
    进入函数时两者都重置——内层函数是独立的抽象单元，这正是规则鼓励的写法。
    """

    def __init__(self, path: Path) -> None:
        """初始化计数器与分派表。"""
        self.path = path
        self.loop_depth = 0
        self.block_depth = 0
        self.in_function = False
        self.found: list[Violation] = []
        self._dispatch = self._build_dispatch()

    def _build_dispatch(self) -> dict[type[ast.AST], Handler]:
        """节点类型 → 检查函数。用查表代替 visit_Xxx，避免违反命名规则。"""
        table: dict[type[ast.AST], Handler] = {}
        table.update(dict.fromkeys(FUNC_NODES, self._visit_function))
        table.update(dict.fromkeys(LOOP_NODES, self._visit_loop))
        table.update(dict.fromkeys(COMP_NODES, self._visit_comprehension))
        table.update(dict.fromkeys(BLOCK_NODES, self._visit_block))
        table.update(dict.fromkeys(IMPORT_NODES, self._visit_import))
        table.update(dict.fromkeys((ast.Global, ast.Nonlocal), self._visit_global))
        table[ast.If] = self._visit_if
        table[ast.IfExp] = self._visit_ternary
        return table

    def visit(self, node: ast.AST) -> None:
        """按节点类型分派；未登记的类型继续向下遍历。"""
        handler = self._dispatch.get(type(node), self.generic_visit)
        handler(node)

    def _add(self, node: ast.AST, rule: str, message: str) -> None:
        line = getattr(node, "lineno", 1)
        self.found.append(Violation(self.path, line, rule, message))

    def _visit_all(self, nodes: Iterable[ast.AST]) -> None:
        for node in nodes:
            self.visit(node)

    def _enter_block(self, node: ast.AST) -> None:
        self.block_depth += 1
        if self.in_function and self.block_depth > MAX_NESTING:
            self._add(node, "nesting", f"语句块嵌套超过 {MAX_NESTING} 层")

    def _visit_block(self, node: ast.AST) -> None:
        self._enter_block(node)
        self.generic_visit(node)
        self.block_depth -= 1

    def _visit_if(self, node: ast.AST) -> None:
        """If 语句：elif 链与首个 if 同层，不额外加深。"""
        if not isinstance(node, ast.If):
            return
        self.visit(node.test)
        self._enter_block(node)
        self._visit_all(node.body)
        self.block_depth -= 1
        if _is_elif(node):
            self.visit(node.orelse[0])
            return
        self.block_depth += 1
        self._visit_all(node.orelse)
        self.block_depth -= 1

    def _check_nested_loop(self, node: ast.AST) -> None:
        if self.loop_depth > 0:
            self._add(node, "nested_loop", "循环内嵌套循环，内层请抽成具名函数")

    def _visit_loop(self, node: ast.AST) -> None:
        self._check_nested_loop(node)
        self.loop_depth += 1
        self._visit_block(node)
        self.loop_depth -= 1

    def _visit_comprehension(self, node: ast.AST) -> None:
        """推导式算作循环，但它是表达式，不增加语句块深度。"""
        self._check_nested_loop(node)
        generators: list[ast.comprehension] = getattr(node, "generators", [])
        if len(generators) > 1:
            self._add(node, "comprehension", "推导式只允许一个 for 子句")
        if any(len(gen.ifs) > 1 for gen in generators):
            self._add(node, "comprehension", "推导式最多一个 if 子句")
        self.loop_depth += 1
        self.generic_visit(node)
        self.loop_depth -= 1

    def _visit_function(self, node: ast.AST) -> None:
        if not isinstance(node, FUNC_NODES):
            return
        if _body_lines(node) > MAX_FUNC_LINES:
            message = f"函数 {node.name} 超过 {MAX_FUNC_LINES} 行"
            self._add(node, "func_length", message)
        saved = (self.loop_depth, self.block_depth, self.in_function)
        self.loop_depth, self.block_depth, self.in_function = 0, 0, True
        self.generic_visit(node)
        self.loop_depth, self.block_depth, self.in_function = saved

    def _visit_ternary(self, node: ast.AST) -> None:
        self._add(node, "ternary", "禁止三目表达式，请改写为 if 语句或查表")
        self.generic_visit(node)

    def _visit_global(self, node: ast.AST) -> None:
        self._add(node, "global", "禁止 global / nonlocal")

    def _visit_import(self, node: ast.AST) -> None:
        if self.in_function:
            self._add(node, "inner_import", "禁止在函数内 import")


def _is_elif(node: ast.If) -> bool:
    """真正的 elif：else 分支只有一个 If，且与父 if 同列。

    `else:` 下单独一个 `if` 与 `elif` 的 AST 结构相同，
    只能靠列号区分——前者多缩进一级，应算作更深一层。
    """
    if len(node.orelse) != 1:
        return False
    child = node.orelse[0]
    return isinstance(child, ast.If) and child.col_offset == node.col_offset


def _body_lines(node: ast.FunctionDef | ast.AsyncFunctionDef) -> int:
    """函数体行数（不含签名与 docstring）。"""
    body = node.body
    if ast.get_docstring(node) is not None and len(body) > 1:
        body = body[1:]
    end = node.end_lineno or node.lineno
    return end - body[0].lineno + 1


def rules_in(source: str) -> set[str]:
    """对一段源码运行控制流类规则，返回命中的规则名（供检查器自测）。"""
    visitor = RuleVisitor(ROOT / "snippet.py")
    visitor.visit(ast.parse(source))
    return {v.rule for v in visitor.found}


# ---------------------------------------------------------------------------
# 跨包导入与循环依赖（仅 src）
# ---------------------------------------------------------------------------


def _package_of(path: Path) -> str:
    """src/pkddz 下的一级子包名；顶层模块（如 cli.py）返回空串。"""
    parts = path.relative_to(SRC).parts
    if len(parts) == 1:
        return ""
    return parts[0]


def _private_target(
    path: Path, node: ast.AST, module: str, *, has_private: bool = False
) -> Violation | None:
    parts = module.split(".")
    if parts[0] != "pkddz" or len(parts) < 2 or parts[1] == _package_of(path):
        return None
    is_deep = len(parts) > 2
    if not (is_deep or has_private):
        return None
    message = f"跨包请只导入 pkddz.{parts[1]} 在 __init__ 中公开的接口"
    return Violation(path, getattr(node, "lineno", 1), "private_import", message)


def private_import_violation(
    path: Path, node: ast.Import | ast.ImportFrom
) -> Violation | None:
    """两种 import 写法均只能跨包访问公开接口，逐一检查多目标导入。"""
    if isinstance(node, ast.ImportFrom):
        if node.level:
            return None
        return _private_target(
            path,
            node,
            node.module or "",
            has_private=any(alias.name.startswith("_") for alias in node.names),
        )
    for alias in node.names:
        violation = _private_target(path, node, alias.name)
        if violation is not None:
            return violation
    return None


def _private_imports(path: Path, tree: ast.Module) -> list[Violation]:
    nodes = [n for n in ast.walk(tree) if isinstance(n, IMPORT_NODES)]
    found = [private_import_violation(path, node) for node in nodes]
    return [v for v in found if v is not None]


def _module_name(path: Path) -> str:
    parts = list(path.relative_to(ROOT / "src").with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _import_targets(stmt: ast.Import | ast.ImportFrom) -> list[str]:
    """一条 import 语句可能指向的模块名（from 包 import 子模块 也算）。"""
    if isinstance(stmt, ast.Import):
        return [alias.name for alias in stmt.names]
    module = stmt.module or ""
    return [module, *(f"{module}.{alias.name}" for alias in stmt.names)]


def _local_imports(path: Path, known: Mapping[str, Path]) -> set[str]:
    """模块级（非函数内）指向本项目模块的 import。"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    stmts = [s for s in tree.body if isinstance(s, IMPORT_NODES)]
    targets = itertools.chain.from_iterable(_import_targets(s) for s in stmts)
    own = _module_name(path)
    return {t for t in targets if t in known and t != own}


def _edges_from(source: str, targets: set[str]) -> list[tuple[str, str]]:
    return [(source, target) for target in targets]


def _release(targets: set[str], indegree: dict[str, int]) -> list[str]:
    """移除一个已排序节点：其依赖的入度减一，返回入度归零的节点。"""
    freed: list[str] = []
    for target in targets:
        indegree[target] -= 1
        if indegree[target] == 0:
            freed.append(target)
    return freed


def cyclic_modules(graph: Mapping[str, set[str]]) -> set[str]:
    """Kahn 拓扑排序：无法剥离的节点位于环上，或被环上模块依赖。"""
    indegree = dict.fromkeys(graph, 0)
    pairs = (_edges_from(s, targets) for s, targets in graph.items())
    for _source, target in itertools.chain.from_iterable(pairs):
        indegree[target] += 1
    ready = [name for name, degree in indegree.items() if degree == 0]
    while ready:
        ready.extend(_release(graph[ready.pop()], indegree))
    return {name for name, degree in indegree.items() if degree > 0}


def _cycle_violations() -> list[Violation]:
    known = {_module_name(p): p for p in sorted(SRC.rglob("*.py"))}
    graph = {name: _local_imports(path, known) for name, path in known.items()}
    cyclic = sorted(cyclic_modules(graph))
    message = "模块级 import 存在环（或依赖环上模块）"
    return [Violation(known[m], 1, "import_cycle", message) for m in cyclic]


# ---------------------------------------------------------------------------
# 汇总
# ---------------------------------------------------------------------------


def _check_file(path: Path) -> list[Violation]:
    text = path.read_text(encoding="utf-8")
    tree = ast.parse(text, filename=str(path))
    visitor = RuleVisitor(path)
    visitor.visit(tree)
    found = visitor.found
    if len(text.splitlines()) > MAX_FILE_LINES:
        message = f"文件超过 {MAX_FILE_LINES} 行"
        found.append(Violation(path, 1, "file_length", message))
    if path.is_relative_to(SRC):
        found.extend(_private_imports(path, tree))
    return found


@functools.cache
def _exempt_lines(path: Path) -> dict[int, str]:
    """行号 → 该行声明豁免的规则名。"""
    lines = path.read_text(encoding="utf-8").splitlines()
    matches = [(i + 1, EXEMPT_RE.search(line)) for i, line in enumerate(lines)]
    return {lineno: m.group(1) for lineno, m in matches if m}


def _is_exempt(violation: Violation) -> bool:
    return _exempt_lines(violation.path).get(violation.line) == violation.rule


def is_excluded_source(path: Path) -> bool:
    """仅判断 path 是否位于 Q-010 批准的具名官方快照目录内。"""
    return any(path.is_relative_to(directory) for directory in EXCLUDED_SOURCE_DIRS)


@functools.cache
def all_results() -> tuple[tuple[Violation, ...], tuple[Violation, ...]]:
    """返回 (违规, 已豁免)。全仓只扫描一次，各测试共享结果。"""
    dirs = (d.rglob("*.py") for d in SCAN_DIRS)
    files = sorted(
        path
        for path in itertools.chain.from_iterable(dirs)
        if not is_excluded_source(path)
    )
    found = list(itertools.chain.from_iterable(_check_file(p) for p in files))
    found.extend(_cycle_violations())
    real = tuple(v for v in found if not _is_exempt(v))
    exempt = tuple(v for v in found if _is_exempt(v))
    return real, exempt
