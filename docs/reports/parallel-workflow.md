# Q-015 真实重试语义补问（item10，2026-11-28）

- 上轮 `8299e7e42e66aa266c33e2ad51bee143c13c2129` 的完整历史保留；本轮分支/main 起始同为该 SHA 且干净，自己的分支对齐最新 main，实际交付基线见 worker_done。
- 本次仅追加 QUESTIONS 的 Q-015 补问及更新此报告；原 QUESTION 前文、所有既定裁决、02/04/05/06、实现/测试/配置及 PROGRESS 不改。
- 补问 `msg_85d6719df182` 尚未返回 Claude 答复；原 `msg_430c928d2bd6` 已确定的 16/2、平台免计费/暂停等初答保持。
- 记录 `reserve(c1) → 平台故障 rollback(c1) → 真实再次执行成功 commit(c1)` 与同 ID 唯一终态的冲突；当前拒绝 commit、重复 reserve 回旧结果不代表已覆盖真实重试。
- 57 定向 + AST、后来 37 专属通过仅为 T-11 阶段证据，不证明该冲突已解决；不宣称 T-11/T-06 整卡完成。
- 三个候选均待答：同 ID 仅重放/新调用换 ID；逻辑 ID + 内部 attempt 终态；所有尝试结束后逻辑结算并明确时间排除。未选方案、不重开 rollback，不新增 wire/config/events/state 语义。
- 文档专属自审核对 QUESTIONS 仅追加及两文件范围，四项与 `git diff --check` 在最终 tip 实际执行；新 SHA、定位、计数与干净状态随本次 worker_done 记录，避免自引用。
- 本轮 main 租约属于 T-08，中央文档无合入权；只正常提交待协调者处理，不合 main、不覆盖业务分支、不 push/PR/清理。
