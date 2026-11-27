# T-01 牌面与编码验收及审核处置记录

日期：2026-11-27。原有功能基线检查通过；本轮修正文档并登记 Q-002、Q-003，均待主人接口裁决，T-01 审核尚未全部关闭。实现及测试保持原状。

## 基线与范围

- 工作区：`/Users/lefthand/orca/workspaces/pkddz/t01-cards`。
- 工作分支：`guoxiang/t01-cards`。
- 本轮重新核验的本地 main：`8f50d3ffc90bebb34be4b9c4e1813eb070a4643f`（`feat: 01`），这是既有 T-01 原始代码提交，不归因为本 worker 的实现成果。
- 上轮文档复验提交：`7e5ddc0b95d8ae070e60bdc224cf1a2607a3dd51`（`docs: verify existing T-01 card implementation`），仅新增验收报告及一条复验进度行，没有实现代码改动。
- 本轮开始时 HEAD 为上述 `7e5ddc0`，工作区干净；相对 main 仅有上轮报告及进度追加行的差异。本轮以新的正常 commit 修正文档，保留历史，不 amend、rebase 或 reset。
- 依据 README、需求 FR-RULE-06、架构 §4、实施计划 T-01、接口契约 §1 和编码规范验收。
- 计划中的 T-01 是“牌面与编码”；牌型识别为 T-02，本次未开展 T-02 或后续任务。

## 既有实现核验

| 验收内容 | 既有实现及证据 |
|---|---|
| 点数与计数向量 | `Rank` 按 `3456789TJQKA2XD` 对应索引 0–14；`CountVec` 为不可变元组，校验长度 15、普通牌上限 4、王上限 1 |
| 具体牌 ID 与点数 | `card_id_to_rank`、`rank_to_card_ids` 覆盖全部 54 张牌，普通牌使用 `rank * 4 + suit`，两王为 52、53 |
| 当前解析行为 | 接受无序牌串、大小写、10、中文及 BJ/RJ 王别名、PASS/过/不出；当前仅删除空白和 ASCII 逗号，两个未明确的边界见 Q-002、Q-003 |
| 规范文本与往返 | `to_text` 按点数升序输出，空向量输出 PASS；表驱动测试与 Hypothesis 验证有效向量往返 |
| 非法输入 | 空输入、未知字符、混合 PASS、超物理张数抛出 `ParseError`；非法 ID 和非法输出向量也有校验测试 |
| 包接口与分层 | `core/__init__.py` 以 `__all__` 导出既有接口；全量测试包含分层与自定义编码规则检查 |

复用 `src/pkddz/core/cards.py`、`src/pkddz/core/__init__.py`、`tests/core/test_cards.py` 的全部既有代码和测试。本轮不改变实现或测试来接受中文标点，也不为别名内插分隔符新增固定某种解释的测试；原有功能验收通过不能代替主人对新接口问题的裁决。

## 审核处置表

| 审核项 | 本轮处置 | 状态 |
|---|---|---|
| “忽略逗号”是否包括 `，`、`、` | 已复现当前拒绝行为，Q-002 列明原文位置、现状、影响、两种选项，推荐接受两种中文标点 | 问题已登记，待主人接口裁决；未实施建议 |
| 先删分隔符导致别名跨片段拼接 | 已复现 `1 0`、`B,J`、`P A S S`，Q-003 对比字符级删除与完整 token 边界及兼容性影响 | 当前行为已复现，待主人接口裁决；行为未改动 |
| 重复 T-01 进度行 | 只删除 `7e5ddc0` 新增的“牌面与编码复验”行，保留 main 原始记录和其他所有行，不追加完成行 | 已修正；文档去重，不取消已通过的检查 |
| 报告依据、归因与关闭状态 | 删除无关的项目目录文件发现表述，区分原始代码与文档验收提交，保留原始检查结果并更正结论 | 已修正；审核仍待接口裁决 |
| T-07 的后续接口使用建议 | 仅记录后续可评估 `counts_from_ids` 和 `Rank(i)` 使用约定，本轮不新增函数、调用约定或测试 | 后续建议，未实现；不扩展 T-01 范围 |

## 解析边界复现

本轮实际执行以下命令，退出码 0：

```bash
uv run python -c 'from pkddz.core import ParseError, parse, to_text
for raw in ("3,4", "3，4", "3、4", "1 0", "B,J", "P A S S", "10 J", "BJ,RJ", "3 PASS"):
    try:
        print(repr(raw), "->", repr(to_text(parse(raw))))
    except ParseError as error:
        print(repr(raw), "-> ParseError:", error)'
```

原样输出：

```text
'3,4' -> '34'
'3，4' -> ParseError: 无法解析牌面字符：，
'3、4' -> ParseError: 无法解析牌面字符：、
'1 0' -> 'T'
'B,J' -> 'X'
'P A S S' -> 'PASS'
'10 J' -> 'TJ'
'BJ,RJ' -> 'XD'
'3 PASS' -> ParseError: 无法解析牌面字符：P
```

`docs/05-interfaces.md:17` 的“忽略空格、逗号”既未列明标点集合，也未明确别名内部的分隔符边界。当前 `_normalize`（`cards.py:128` 起）先删空白、ASCII 逗号，再替换别名；`tests/core/test_cards.py:163` 明确要求全角逗号输入失败。这些是实现和测试的现状，不是主人的接口裁决。

| 问题 | 当前行为 | 选项 | 建议与状态 |
|---|---|---|---|
| Q-002 | `,` 可用，`，`、`、` 抛出 `ParseError` | A 仅 ASCII；B 同时接受三种分隔符 | 推荐 B，改善中文输入容错；待主人裁决 |
| Q-003 | 字符级删除允许拆开的别名重新拼接 | A 保留字符级删除；B 仅完整 token 之间允许分隔符，拒绝被拆开的别名 | 倾向 B，使别名边界可预测，但会收紧当前容错范围；待主人裁决 |

完整背景、精确位置、可选方案和影响见 `docs/QUESTIONS.md`，其中保留 Q-001 原文，并顺序新增 Q-002、Q-003。Q-002 决定分隔符字符集合，Q-003 决定分隔符可出现的位置，二者须分别裁决；建议均未实施。

## 实际检查记录

### 上轮文档验收的原始结果（7e5ddc0）

上轮执行 `uv sync --locked` 成功，环境为 Python 3.13.7，锁文件未改动；以下命令和输出为上轮原始记录：

| 完整检查命令 | 退出码 | 实际输出 |
|---|---|---|
| `uv run ruff format --check` | 0 | `26 files already formatted` |
| `uv run ruff check` | 0 | `All checks passed!` |
| `uv run mypy src` | 0 | `Success: no issues found in 13 source files` |
| `uv run pytest` | 0 | `189 passed in 0.85s` |

上轮使用项目默认 pytest 配置执行全量检查，默认排除 live、slow、perf。T-01 专项共 147 个测试，其余 42 个为工程规则测试，上轮未新增测试。

上轮另用 Python 标准库 trace 实际核验核心模块行覆盖率，无需添加依赖：

```bash
uv run python -m trace --count --summary --missing \
  --coverdir /tmp/pkddz-t01-coverage \
  --ignore-dir '/Users/lefthand/orca/workspaces/pkddz/t01-cards/.venv:/opt/homebrew' \
  --module pytest tests/core/test_cards.py
```

上轮退出码 0，输出 `147 passed in 0.69s`；`pkddz.core.cards` 为 82 行、100% 行覆盖率，满足 core ≥95% 的要求。此处保留原始证据，不将其描述为本轮重测覆盖率；覆盖率产物未加入提交。

### 本轮审核文档修正后的完整检查

本轮实际重新执行四项完整检查，结果如下，四项退出码均为 0：

| 完整检查命令 | 退出码 | 本轮实际输出 |
|---|---|---|
| `uv run ruff format --check` | 0 | `27 files already formatted` |
| `uv run ruff check` | 0 | `All checks passed!` |
| `uv run mypy src` | 0 | `Success: no issues found in 13 source files` |
| `uv run pytest` | 0 | `189 passed in 0.20s` |

使用项目默认 pytest 配置，默认排除 live、slow、perf；既有测试总数为 189，其中 T-01 专项 147 项，本轮不新增测试。这些结果证明原有功能基线继续通过，不代表 Q-002、Q-003 的接口边界已经获准。

## 进度记录去重及交付范围

重新比对 `git show 7e5ddc0 -- docs/PROGRESS.md`，安全确认仅移除该提交新增的唯一一行：原第 10 行、日期 `2026-11-27`、任务名 `T-01 牌面与编码复验`，其改动文件栏为 `docs/reports/t01-acceptance.md, docs/PROGRESS.md（复用 main 的既有实现和测试）`。其余行原样保留，未追加新的 T-01 完成记录；复验及本轮审核详情统一记录在本报告。

保留的 main 原始 T-01 完成记录仍位于 `docs/PROGRESS.md:9`：

> T-01 牌面与编码 | 2026-11-27 | src/pkddz/core/cards.py, src/pkddz/core/__init__.py, tests/core/test_cards.py, docs/PROGRESS.md | 新增 147；全量 189 | 无；格式、ruff、mypy、pytest 全通过，cards.py 行覆盖率 100%

这是一条既有历史完成记录，其测试结果继续保留；文档去重不取消已通过的检查。当前新接口疑问及审核未关闭状态以本报告和 Q-002、Q-003 为准。

本轮仅修改 `docs/QUESTIONS.md`、`docs/PROGRESS.md`、`docs/reports/t01-acceptance.md`。交付为原分支上的新正常文档提交；`05-interfaces.md`、`src`、`tests`、项目配置及依赖锁文件保持不变，未 push、开 PR、merge 或操作其他工作区。

本轮实际执行 `git diff --exit-code main -- src tests pyproject.toml uv.lock docs/05-interfaces.md docs/PROGRESS.md`，退出码 0、无输出，确认代码和测试行为未修改、接口无 diff，且进度表已与 main 逐字一致；`git diff --check` 退出码 0。最终 commit SHA 和提交后的工作区状态由本轮 worker_done 完成报告提供，保留本报告的正常提交历史。

剩余工作是等待主人分别裁决 Q-002、Q-003，再按裁决处理实现与测试；原有功能基线通过不等于整个 T-01 审核闭环完成。
