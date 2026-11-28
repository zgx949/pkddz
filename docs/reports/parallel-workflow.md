# Q-013 限定口径与待答记录合入（item10，2026-11-28）

- 原审 `cbb4d682c9475cbc0d781f9a35268ec1bf318f6c`；独立报告 `item10-ud001-cbb4d68-recheck.txt` 确认 P2-1/P2-2 关闭、无新问题，不冒称架构师亲读新 SHA。
- 本轮干净 main/rebase 基线 `e85ba3d4b8bf30b1dfe4905b4a1e7d9d2ed707f4`；原审重放 tip `fe99219aaab5d19f0404af81ca5a422accc94879`，四笔 range-diff 全部 `=`，保留全部 T-08/T-09/T-26。
- 02 严格仍只有原审 FR-RULE-11 / AC-03 两行具名 UD-001，不扩机制；固定官方、三项齐全证明、三类回归、原10000+44/配置2/规范1、新增UD单列/未知0及原动作集/反例保留均不变。
- 本轮相对重放 tip 仅 Q-014 合入历史元数据、Q-016 待答登记、一条非 T 任务 PROGRESS“Q013限定UD001验收口径与待答记录”及本报告；02/05/04/06/实现/测试/config 不改。
- Q-014 据各自 PROGRESS/短报告记录中央8299e7e、T-08 main5c5f3a0、T-09 main15671ff、T-26 maine85ba3d已实际复验合入，不重写早先待答历史或裁决。
- Q-015 全章及真实重试补问待 Claude 状态逐字保留；T-06/T-11 不随文档任务关闭，不接手业务实现。
- Q-016 按协调者 `msg_6d44fcc88cc5` 登记 T-10 重复响应字段、owner/预检次序、事件边界、多重错误/暂停四问，均待 Claude；不选建议、不改协议，与 T-11 重试问题分开。
- rebase阶段四项实际退出0：格式96文件、mypy38源文件、1741 passed/61 deselected/0跳过；61为60 perf + 1 slow，slow由T-26此前独跑通过，本轮默认检查不重跑slow/perf。
- 最终新增 commit/main SHA、分支及合后 main 四项/diff检查和两处干净状态随本次 worker_done记录，避免自引用和旧SHA证据替代。
- 按本轮唯一main租约仅 ff-only 精确已测中央文档tip，main复验后释放；不合其他业务分支、不 push/PR/清理、不另启worker。
