# Q-015 主人默认内部模型授权（item10，2026-11-28）

- 基线 `f9e6b7abbb5637bb21cb21039907783d0e027671` 的已合历史完整保留；本轮分支/main 起始同为该 SHA 且干净，自己的分支 rebase 最新 main 无冲突。
- 来源：主人 item17 `e286` 原话及协调者 `msg_e5dbdd0f5b37`；准确登记“主人授权协调者选择默认内部模型并先查明确文档”，历史未答仍保留，不冒称 Claude 补问已答或代码已验收。
- 默认模型：逻辑 request_id 重试稳定、实际执行 attempt_id 唯一；attempt 幂等互斥终态、失败平台 attempt 回滚不重开，新 attempt 可成功，逻辑最多一次 commit 计费，成功重复只重放，pending 不并发绕过配额。
- 回滚仅归还本 attempt 实际预留/归责时间次数，不退其他成功调用、不倒退单调时间/补空余额；16/2、平台免计费、玩家/未知归责 commit 记因及暂停两态/拒 reserve-commit/可 rollback 保持。
- 有更具体明确文档时 T-11 先遵守并报告，不为 helper 命名再请主人选择；T-11 实现及验收仍归原 worker，不新增 wire/事件/config 字段。
- 本轮仅 QUESTIONS 的 Q-015、此报告及一条真实非 T 任务 PROGRESS；02/05/04/06/实现/测试/config 不改，Q-013/Q-014 和 Q-016 全文保留，后者仍待 Claude，不外推 e286 授权。
- T-06/T-11/T-10 不因登记而完成；本轮不合业务分支、不 push/PR/清理、不另启 worker。
- 最终精确 tip 的四项/diff检查、计数与分支/main SHA及两处干净状态随本次 worker_done 记录；按新唯一租约 ff-only 精确已测 tip，main 四项复验后明确释放租约。
