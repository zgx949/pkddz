# Q022终态补充与Q023单行例外登记（2026-11-28）

- 起始分支/main均干净，基线 `132283df1431b72c84b9c9b0eb488c67c9fe62d1`；保留
  central-q017-freeze正常历史。仅QUESTIONS追加Q022有效补充、独立Q023及本报告。
- 完整来源：Gemini msg_4f260aa4ffce答msg_ff3c6b45a593，及msg_6fe6c961a305答
  msg_fb1d42f6cc65；均为架构裁决，未批准ab6713d或T16增量实现、未授main租约。
- Q022记录引擎record_input_failure内部三字段封套：failure_kind=input_validation、
  合法安全非空≤64字符串request_id否则null、嵌套已脱敏input；正常submit仅六白名单字段。
  恢复严查真实失败事件与封套，并交叉核对无动作/拒绝/缓存，矛盾GameBoundaryError；
  普通ok=false不猜、无ID仅计次数，不重验脱敏input、不恢复秘密或重开COMMITTED。
- 安全ID校验→T10严格owner业务缓存→本座已知失败→实时预检，跨席不泄露；独立
  KnownInputFailureError/桥固定PLAYER_FAILURE，零新attempt/事件/二扣，新ID可纠正。
  reason/cards重开、emotion对照、通用失败/无ID、三类矛盾、跨席及R2关闭态原反例保持。
- 原四既有文件最小授权与禁止范围不扩大，无外部wire/事件类型/DB schema/05升级；
  T17须新SHA原独立复核及架构终审。本轮不执行或宣称其修复测试通过。
- Q023仅cli.py的def stats声明行一处noqa PLR0913，原理由“Typer声明式CLI七选项，
  立即封装StatsRequest（Q-023）”；七声明立即打包、其余函数≤5参数、06§8每文件≤1。
  无配置/依赖/其它函数放宽；T16补导出/真实只读CLI后仍待定向独立增量审及架构终审。
- 既有QUESTION字节前缀、05v0.7、机器Schema、PROGRESS、业务/测试/配置/依赖/锁/
  公共入口保护；本轮无main租约，派工时T24持有，未获完成回执不记已合，不报M4/M5。

提交前轻量来源/封套与优先级/≤64及null/矛盾拒绝/单行例外/历史prefix/保护hash均退出0；
两份JSON经真实ToolCalledPayload/FrozenJson往返一致，仅验证既有容器，不冒称新恢复行为已实现。
正常提交后仅rebase当时main一次，最终精确SHA/基线、实际四项/默认pytest/diff退出码及
clean随worker_done交协调者精确复核。若验证期间main前进，注明待最终对齐复验，
不以旧tip冒称新tip；无main/PROGRESS写入、push/PR/清理/helper/付费或后序任务。

本轮正式合入记录（以上准备阶段原文完整保留）：原审5914875e0aa5379b5463dc172836d52ba1eba7f8
经协调者完整diff/来源及轻量核对通过，来源q022-terminal-q023-coordinator-review.md及其脚本；
原准备132283d基线的format211/mypy73/2564通过/62排除、四项/diff均0只归原准备精确tip。
当前确认T24真实合9136fd87、T28真实合8b6c04e8并各释放，来源各自报告/PROGRESS41、42；
本轮另授唯一文档租约，干净最新基线8b6c04e83fe275cbfe7a2641f3a4c496b82479b4上等价rebase
得ae0ee89f6e2741ce9bc4038a593213780fab2275，range-diff为=，事实追加前两原审blob完全相同。
仅QUESTIONS/本报告事实追加及PROGRESS唯一非T第43行；旧QUESTION与原封套/优先级/Q023
例外逐字保护，05v0.7 blob49112099、06、wire-v0.6 SHA256 4c5c8f0eacdcd79a4f4c1a62d3a5cc546652a67b61c44d74c645ca4310ffcb8f及实现/测试/锁/公共入口不改。
独立t17-rereview-c146e20/review.md：c146e203的179/37/82/350/42过且R1/R2关闭，新51邻界
46过5失败归C1-P2仍阻塞，原作者限定修复不升级新规范/授权；非本文档作者执行或架构批准。
独立t16-cli-review-10c1488/review.md：10c14881字符串"null"与None文本混淆1P2待修，
Q023只批准lint例外，不报T17/T16整卡终审通过或M3/M4/M5完成，不纳入未合实现。
本分支预检发现缺既有extras/Node依赖，仅按原锁uv sync --locked --extra server --extra llm
及原package-lock的离线npm ci补足环境，不改依赖声明或锁。
最终精确tip的分支及合后main四项/默认pytest、文档保护与两JSON/hash、gen:types --check、
diff/clean和准确SHA/实际结果随worker_done；不重跑全前端/浏览器或slow/perf/live，不接后序。
