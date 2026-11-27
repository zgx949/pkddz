# T-01 解析契约 v0.2 验收摘要

日期：2026-11-27。主人已批准 Q-002/Q-003 均 B，规范、解析与测试同步完成。

- 修订基线：`main@18d9ba2`；原分支从 `dd7e60e` 快进，完整保留 T-02。
- 原始代码归因：`8f50d3f` 为既有实现；`7e5ddc0`、`012cff9`、`dd7e60e` 仅文档提交。
- `docs/05-interfaces.md` 升 v0.2，仅改版本及 §1 解析约定，§2 起逐字不变。
- 裁决原话“按照架构师的说法来做”及落实内容见 `docs/QUESTIONS.md` Q-002/Q-003。

接受 `3，4`、`3、4`、`10，BJ、RJ`，三种标点及既有空白可混用、重复或置于首尾。
拒绝 `1 0`、`B,J`、`P A S S`、`小 王` 等拆开别名，抛 `ParseError`。
保留大小写、完整别名、相邻 `10BJRJ`、物理张数、未知字符及 PASS 独占动作校验。
实现按分隔符分段，每段先校验完整别名再组合；公开签名及依赖不变。

| 完整检查命令 | 修订分支结果（退出码均为 0） |
|---|---|
| `uv run ruff format --check` | `33 files already formatted` |
| `uv run ruff check` | `All checks passed!` |
| `uv run mypy src` | `Success: no issues found in 15 source files` |
| `uv run pytest` | `535 passed in 0.49s` |

新增 83 项回归；T-01 专项 230 项，标准库 trace 实测 `cards.py` 行覆盖率 100%。
全量包含 T-02；按项目默认配置排除 live、slow、perf，Q-001/Q-004/Q-005 原文保留。
`docs/PROGRESS.md` 追加实质修订行“T-01 解析契约 v0.2 修订（Q-002/Q-003）”。
原始 T-01/T-02 记录保留，历史文档复验重复行未恢复；本次无新增待裁决接口问题。

本表为修订分支实测结果；快进合入本地 main 后的四项复验结果随交付消息报告。
