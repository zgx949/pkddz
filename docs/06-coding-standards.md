# 06 编码规范（v0.1，强制执行）

> 本规范是硬约束。每条规则都标注了**执行者**：`ruff`、`mypy`、`rules`（`tests/test_code_rules.py` 自定义 AST 检查）、`layering`（`tests/test_layering.py`）、`review`（架构师评审）。
> CI 命令：`uv run ruff format --check && uv run ruff check && uv run mypy src && uv run pytest`。任何一项失败即不得合入。

---

## 1. 设计原则（第一性原理）

1. **先问“这件事本质上是什么”**：斗地主 = 一个确定性状态机（规则）+ 一串不可变事实（事件）+ 若干观察者（选手、统计、演出）。代码结构必须直接映射这三样东西，不为“以后可能用到”增加抽象。
2. **单一职责**：一个模块只回答一个问题。`patterns.py` 只回答“这些牌是什么牌型”，`compare.py` 只回答“能不能压”。
3. **显式优于隐式**：不用魔法方法重载业务含义、不用元类、不用全局可变状态、不用猴子补丁。
4. **纯函数优先**：`core` 全部为纯函数；IO（数据库、网络、时钟、随机数）只出现在边界层，并通过参数注入。
5. **数据与行为分离**：数据用 `frozen` dataclass / pydantic 模型；行为写成作用于数据的函数。禁止“上帝对象”。
6. **失败要响亮**：不吞异常；不用 `except Exception: pass`；错误用领域异常类表达。
7. **简洁**：能用 10 行写清楚的，不写 30 行；能删的代码就删。

`review`

---

## 2. 分包与依赖

### 2.1 分包职责

| 包 | 唯一职责 | 允许 IO |
|---|---|---|
| `core` | 斗地主规则：牌、牌型、压制、出牌生成、计分 | 否 |
| `store` | SQLite 持久化与导出 | 是（磁盘） |
| `engine` | 单局状态机、事件、回合、预算、判罚、观测 | 否（时钟注入） |
| `stats` | 榜单与置信区间 | 否 |
| `agents` | 选手：工具层、bot、LLM 适配器、MCP | 是（网络） |
| `tournament` | 牌组集、轮座、调度 | 是 |
| `tts` | 语音合成提供方 | 是 |
| `show` | 事件 → 时间轴 | 否 |
| `server` | HTTP / WS 组装层，不含业务逻辑 | 是 |

### 2.2 依赖方向（`layering`）

```
core ← store ← engine ← {stats, agents, show} ← tournament ← server
                          tts ← show
```

- 只允许向左（下层）依赖，禁止反向、禁止同层互相依赖（`agents` 与 `show` 互不依赖）。
- **包内也禁止循环 import**：模块级 import 图必须是 DAG（`rules`）。

### 2.3 跨包调用（`rules` + `ruff TID`）

- 每个包在 `__init__.py` 中用 `__all__` 声明公开接口；**跨包只能 import 公开接口**：`from pkddz.core import legal_moves`，禁止 `from pkddz.core.movegen import _gen_planes`。
- 禁止访问其他包以 `_` 开头的名字。
- 禁止相对导入（统一 `from pkddz.xxx import ...`）。
- 禁止 `import *`。
- 禁止在函数内部 import 来规避循环依赖（类型检查用 `if TYPE_CHECKING:` 除外）。

---

## 3. 控制流

| 规则 | 限制 | 执行者 |
|---|---|---|
| **严禁多层循环** | 循环体（`for`/`while`/推导式）内不得再直接出现循环；内层循环必须抽成具名函数 | `rules` |
| 推导式 | 只允许一个 `for` 子句，最多一个 `if` 子句 | `rules` |
| **严禁三目表达式** | 禁止 `a if cond else b`，一律改写为 `if` 语句或查表 | `rules` |
| 嵌套深度 | 函数体内语句块嵌套 ≤ 3 层（`if`/`for`/`with`/`try` 都算） | `rules` |
| 圈复杂度 | ≤ 8 | `ruff C901` |
| 分支数 | ≤ 8 | `ruff PLR0912` |
| return 数 | ≤ 4 | `ruff PLR0911` |
| 函数参数 | ≤ 5（超过则打包成 dataclass） | `ruff PLR0913` |
| 函数长度 | ≤ 40 行（不含 docstring） | `rules` |
| 文件长度 | ≤ 400 行 | `rules` |
| 提前返回 | 优先用卫语句（guard clause），减少 `else` | `ruff RET` |
| 布尔参数 | 禁止位置布尔参数（必须关键字） | `ruff FBT` |
| 魔法数字 | 业务常量必须具名（如 `FULL_DECK = 54`） | `ruff PLR2004` |
| 可变默认参数 | 禁止 | `ruff B006` |
| `print` | 禁止（用 `logging`；CLI 用 `typer.echo`） | `ruff T20` |
| 裸 `except` / 吞异常 | 禁止 | `ruff E722, S110, BLE` |
| `assert` 做业务校验 | 禁止（测试除外） | `ruff S101` |
| `global` / `nonlocal` | 禁止 | `rules` |
| lambda 赋值给变量 | 禁止 | `ruff E731` |

**多层循环示例**

```python
# ✗ 禁止
for rank in ranks:
    for n in range(1, 5):
        ...

# ✓ 正确：内层抽成具名函数，函数名就是注释
for rank in ranks:
    moves.extend(_same_rank_moves(hand, rank))
```

**三目表达式示例**

```python
# ✗ 禁止
role = "landlord" if seat == LANDLORD_SEAT else "farmer"

# ✓ 正确
role = "farmer"
if seat == LANDLORD_SEAT:
    role = "landlord"
```

---

## 4. 格式与命名

- **行宽 ≤ 88**（`ruff E501`，format 也按 88）。中文按显示宽度计，长中文注释主动换行。
- 格式化统一用 `ruff format`，不讨论风格。
- 命名（`ruff N`）：模块/函数/变量 `snake_case`，类 `PascalCase`，常量 `UPPER_SNAKE`；私有加 `_` 前缀。
- 名字表达**业务含义**：`landlord_seat` 而不是 `ls`、`s0`。单字母只允许 `i/j`（索引）与数学公式中的约定符号。
- 布尔变量/函数用 `is_`/`has_`/`can_` 开头：`can_beat`、`is_my_turn`。
- 禁止缩写（领域通用词除外：`id`、`ms`、`tts`、`llm`、`ws`）。

---

## 5. 类型

- `mypy --strict` 全绿；禁止 `Any` 出现在公开接口（`ruff ANN401`）。
- 禁止 `# type: ignore` 不带错误码与理由：必须写成 `# type: ignore[code]  # 理由`（`ruff PGH003`）。
- 领域值用 `NewType` 或 `Enum`：`Seat`、`Rank`、`PatternKind`。不用裸 `int`/`str` 传业务含义。
- 数据结构默认 `frozen=True`，需要可变必须写注释说明理由。

---

## 6. 注释与文档

### 6.1 必须写（`ruff D` + `rules` + `review`）

- **每个模块**：模块 docstring，说明“这个模块回答什么问题”，以及它在分层中的位置。
- **每个公开函数/类**：docstring，说明做什么、参数含义、返回值、可能抛出的异常。
- **关键位置必须写“为什么”**：
  - 规则细节与地方规则差异（如“翅膀不能与主牌同点，见 FR-RULE-03”）；
  - 公平性与信息隔离相关代码（如“此处不得返回他家手牌，见 NFR-03”）；
  - 并发、锁、事务边界；
  - 幂等与过期判断；
  - 任何非显而易见的算法（组合生成、bootstrap）；
  - 性能取舍。
- 引用需求编号：`# FR-ENG-03: 同一 request_id 只生效一次`，便于追溯。

### 6.2 不要写

- 复述代码的注释（`i += 1  # i 加一`）。
- 被注释掉的代码（`ruff ERA`）。
- 没有负责人的 `TODO`：必须写成 `# TODO(T-xx): ...`（`ruff TD`）。

### 6.3 docstring 风格

Google 风格，中文：

```python
def can_beat(move: Move, prev: Move) -> bool:
    """判断 move 能否压过上家 prev。

    规则见 FR-RULE-02：同型同长比主牌点数；炸弹压非炸弹；王炸最大。

    Args:
        move: 本家要出的牌型，不能是 PASS。
        prev: 上家出的牌型，不能是 PASS。

    Returns:
        能压过返回 True。
    """
```

---

## 7. 测试

- 测试目录结构镜像 `src`：`src/pkddz/core/patterns.py` ↔ `tests/core/test_patterns.py`。
- 规则类测试用**表驱动**（`pytest.mark.parametrize`），每个用例带说明 id。
- 覆盖率：`core` ≥ 95%，`engine` ≥ 90%，其他 ≥ 80%。
- 测试代码同样受行宽、命名、三目禁令约束；可以放宽函数长度、`assert`、魔法数字。
- 禁止在测试里 `sleep` 等真实时间；时钟和随机数一律注入。

---

## 8. 例外流程

确实需要破例（例如性能热点里必须用双层循环）时：

1. 在该行写 `# rule-exempt: <规则名> <理由>`，自定义检查会识别并放行；
2. 在 `docs/QUESTIONS.md` 登记，由架构师批准；
3. 每个文件的例外数 ≤ 1，全仓例外清单由 `rules` 输出，评审时逐条复核。

`ruff` 规则的行内豁免 `# noqa: XXX` 同样必须附理由，且遵循同一流程。
