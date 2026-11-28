# 并行流程与集中裁决合入（item10，2026-11-28）

- 原审目标：`3c6edc2a1e55640776cc919ca60d2406a44a13a2`；本轮 main/rebase 基线：`016f8a46e29768811c427281d3e8f3b7e4def06d`，两工作区起始干净。
- 在 `guoxiang/parallel-workflow` 无冲突 rebase；两笔原审提交的 `range-diff` 均为 `=`，04 与 Q-006～Q-009 原审补丁等价，main 上全部 T-04 内容保留。
- 原审 04：每 agent 一张卡、约 5 线、单一文件所有权、冻结接口、逐卡验收和排队合入；dsh 仍待首次配置，CLI 安装不代表真实接入。
- 本次新增：Q-010 有条件批准及六项限制完整登记，来源请求 `msg_c9f83ba8d7d3`；Q-009 来源改为协调者转交架构师对请求 `msg_e8d48d06737a` 的裁决，语义不变。
- 本次只改 QUESTIONS、此报告与 PROGRESS 的文档完成记录；05/06、实现、测试、全局配置及 T-04 产物相对基线不变；Q-010 的边界实现仍由 T-06 原 worker 独占。
- Q-011 尚未裁决，不登记为已批准，也不因此等待文档合入；T-05/T-07/T-13 等未合入任务不宣称完成。

| rebase 后检查（当前代码基线） | 退出码 / 结果 |
|---|---|
| `uv run ruff format --check` | 0；40 文件 |
| `uv run ruff check` | 0 |
| `uv run mypy src` | 0；17 源文件 |
| `uv run pytest` | 0；1084 passed，60 deselected（默认排除 perf），跳过 0 |

- 文档专属自审：`git diff --check`；核对新增仅文档/进度、Q-010 六项限制及 Q-009 来源修正，默认检查不冒充 perf/live/slow 验收。
- 本轮唯一合入者仅以精确已测 tip 执行本地 ff-only；最终新增提交/main SHA、分支与 main 四项复验及干净状态随同次 `worker_done` 记录，避免报告自引用。
- 合入结束即释放本轮租约，由协调者安排后续 T-05/T-07 队列；不 push/PR、不清理、不处理其他业务分支。
