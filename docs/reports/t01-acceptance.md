# T-01 验收摘要

日期：2026-11-27。既有牌面编码、ID↔点数、CountVec、parse/to_text 功能基线通过。
Q-002、Q-003 仍待主人接口裁决，T-01 审核尚未全部关闭。

- 原始代码：`main@8f50d3f`，为既有提交；本 worker 复用实现及 147 项专项测试。
- 文档提交：`7e5ddc0` 记录复验，`012cff9` 处理审核；两者均未改实现。
- 本轮起点：`guoxiang/t01-cards@012cff9`；仅精简本报告，保留提交历史。

| 完整检查命令 | 本轮实际结果（退出码均为 0） |
|---|---|
| `uv run ruff format --check` | `27 files already formatted` |
| `uv run ruff check` | `All checks passed!` |
| `uv run mypy src` | `Success: no issues found in 13 source files` |
| `uv run pytest` | `189 passed in 0.21s` |

按项目默认配置执行全量检查，默认排除 live、slow、perf；本轮未新增测试。

- 进度去重：`012cff9` 仅删除 `7e5ddc0` 新增的复验行；原始完成记录保留于 `docs/PROGRESS.md:9`，未追加重复行。
- Q-002：逗号是否包括 `，`、`、`；现状拒绝，推荐接受，待裁决。
- Q-003：别名内部能否插分隔符；现状会拼接，倾向完整 token 边界，待裁决。

详细复现、选项及影响见 `docs/QUESTIONS.md`；授权推进 T-02 不代表接受接口建议。

格式文件数：`ruff format --check --verbose` 的输入与 main 文件树核对，差异仅为本报告。
main 为 26 个，分支为 27 个；`docs/reports/t01-acceptance.md` 是已跟踪的正式 Markdown。
该文件未被忽略、不是临时产物，故保留；无需清理或提交临时文件。

`src/`、`tests/`、配置及 `docs/05-interfaces.md` 均未改动，进度表仍与 main 一致。
本轮仅精简报告并作本地文档提交；四项检查通过，未修改解析行为或开展 T-02。
