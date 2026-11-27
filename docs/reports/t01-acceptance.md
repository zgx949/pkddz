# T-01 牌面与编码验收记录

日期：2026-11-27。结果：既有实现满足 T-01，保留全部实现与测试，本次仅提交验收记录。

## 基线与范围

- 工作区：`/Users/lefthand/orca/workspaces/pkddz/t01-cards`。
- 工作分支：`guoxiang/t01-cards`。
- 基线分支：本地 `main`。
- 基线 SHA：`8f50d3ffc90bebb34be4b9c4e1813eb070a4643f`（`feat: 01`）。
- 初始 HEAD 与 main 相同，`git diff --stat main...HEAD` 无输出，工作区干净。
- 当前工作区及项目主目录未发现 `AGENTS.md`；依据 README、需求 FR-RULE-06、架构 §4、实施计划 T-01、接口契约 §1 和编码规范验收。
- 计划中的 T-01 是“牌面与编码”；牌型识别为 T-02，本次未开展 T-02 或后续任务。

## 既有实现核验

| 验收内容 | 既有实现及证据 |
|---|---|
| 点数与计数向量 | `Rank` 按 `3456789TJQKA2XD` 对应索引 0–14；`CountVec` 为不可变元组，校验长度 15、普通牌上限 4、王上限 1 |
| 具体牌 ID 与点数 | `card_id_to_rank`、`rank_to_card_ids` 覆盖全部 54 张牌，普通牌使用 `rank * 4 + suit`，两王为 52、53 |
| 容错解析 | `parse` 接受无序牌串，忽略空白与英文逗号，支持大小写、10、中文及 BJ/RJ 王别名、PASS/过/不出 |
| 规范文本与往返 | `to_text` 按点数升序输出，空向量输出 PASS；表驱动测试与 Hypothesis 验证有效向量往返 |
| 非法输入 | 空输入、未知字符、混合 PASS、超物理张数抛出 `ParseError`；非法 ID 和非法输出向量也有校验测试 |
| 包接口与分层 | `core/__init__.py` 以 `__all__` 导出既有接口；全量测试包含分层与自定义编码规则检查 |

复用文件：`src/pkddz/core/cards.py`、`src/pkddz/core/__init__.py`、`tests/core/test_cards.py`，三者均无本次改动。未发现需要补齐的 T-01 功能或测试缺口，因此未新增实现、测试或依赖。

## 实际检查结果

先执行 `uv sync --locked`，成功按既有锁文件创建本工作区环境，Python 为 3.13.7，锁文件未改动。

| 完整检查命令 | 退出码 | 实际输出 |
|---|---|---|
| `uv run ruff format --check` | 0 | `26 files already formatted` |
| `uv run ruff check` | 0 | `All checks passed!` |
| `uv run mypy src` | 0 | `Success: no issues found in 13 source files` |
| `uv run pytest` | 0 | `189 passed in 0.85s` |

使用项目默认 pytest 配置执行全量检查，默认排除 live、slow、perf。T-01 专项共 147 个测试，其余 42 个为工程规则测试，本次未新增测试。

另用 Python 标准库 trace 实际核验核心模块行覆盖率，无需添加依赖：

```bash
uv run python -m trace --count --summary --missing \
  --coverdir /tmp/pkddz-t01-coverage \
  --ignore-dir '/Users/lefthand/orca/workspaces/pkddz/t01-cards/.venv:/opt/homebrew' \
  --module pytest tests/core/test_cards.py
```

退出码 0，输出 `147 passed in 0.69s`；`pkddz.core.cards` 为 82 行、100% 行覆盖率，满足 core ≥95% 的要求。覆盖率产物保存在工作区外，未加入提交。

## 进度、问题与交付

本次改动仅为 `docs/PROGRESS.md` 和本报告 `docs/reports/t01-acceptance.md`。进度表追加记录：

> T-01 牌面与编码复验 | 2026-11-27 | docs/reports/t01-acceptance.md, docs/PROGRESS.md（复用 main 的既有实现和测试） | T-01 147；全量 189；本次未新增 | 无阻塞；完整格式检查、ruff、mypy、pytest 全通过，cards.py 行覆盖率 100%；05-interfaces.md 未改动

`docs/QUESTIONS.md` 未改动，没有新增待裁决的 T-01 问题；既有 Q-001 仍待定，原裁决明确“P0 按默认值推进，不阻塞”。所有 `05-interfaces.md` 均未编辑，`git diff --quiet main -- docs/05-interfaces.md` 退出码为 0。

交付为 `guoxiang/t01-cards` 上包含本报告及进度追加行的本地验收提交；未 push、创建 PR、合并或操作其他工作区。
