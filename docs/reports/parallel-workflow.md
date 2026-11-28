# 并行流程交付（item10，2026-11-28）

- 分支：`guoxiang/parallel-workflow`；起始 main/HEAD：`f7fa009680a4b404e83e346b531218ca2d9e3fb4`，起始工作区干净、无远端。
- 04：每 agent 一张卡、约 5 条开发线、单一文件所有权；worker 专属报告，协调者集中 QUESTIONS/公共导出/审查/进度及队列合入。
- 依赖：T-04/T-05/T-07/T-13/T-26 可在接口冻结后独立开发；缺口先集中裁决，T-10 等集成门槛、T-13/T-14 分卡验收保留。
- 追加授权：独占登记架构师 2026-11-28 的 Q-006/Q-007/Q-008（消息 `msg_19f2d9c825a9` / `msg_14c7e2ffa4ee`）；T-13 独占 dealset CLI/必要 tournament 导出，core 公共导出由协调者集成。
- Q-009 补充：按 `q009-s311-ruling.md` 集中登记确定性发牌单行 S311 豁免；在原 `d70cb41` 后新增正常 commit，本次只追加 QUESTIONS、更新本报告，保留既有裁决及原 04 内容。
- 范围：仅 `docs/04-implementation-plan.md`、`docs/QUESTIONS.md` 的新增裁决及本报告；既有裁决、05/06、PROGRESS 和实现文件保持原样。
- 执行：本机 Codex；dsh 仍待首次配置，CLI 安装不代表真实接入；未购买服务、改模型或读取/打印秘密。

| 历史首轮检查（旧交付，非新 tip 证据） | 退出码 / 结果 |
|---|---|
| `uv run ruff format --check` | 0；35 文件 |
| `uv run ruff check` | 0 |
| `uv run mypy src` | 0；16 源文件 |
| `uv run pytest` | 0；780 passed，跳过 0 |

- 文档专属自审：`git diff --check` 退出 0；QUESTIONS 仅追加且逐项核对裁决，无新增测试或 T 任务完成声明；默认检查不替代未来 live/slow/perf 专属验收。
- 本次 rebase 基线、新 tip 精确 SHA 与该 SHA 的四项复验结果随本次 `worker_done` 记录，避免自引用；若检查中 main 推进则报告差异，待队列再对齐重验，不争抢 T-04 的 main 合入租约。
- 待办：协调者将含 Q-009 的新 tip 补送架构师审查后排队合入，旧 `d70cb41` 的审查结论不替代新 SHA；本 worker 不合 main、不 push、不等待其他开发线。
