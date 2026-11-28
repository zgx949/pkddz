# Q-021 / item10 v0.7 文档准备（2026-11-28）

- 分支 `guoxiang/central-q017-freeze`；起始分支/main 干净且均为
  `9056f3fe9972e28886f4752812d324f7c9c16589`，已确认 v0.6 与权威机器文件真实落 main。
  本轮只准备分支，精确交付 SHA 随 worker_done，避免自引用。
- 交付前 main 更新为 `3756279d9adefea690f083a4fe63e390f0fa386d`；原准备提交 b13bccbc
  等价重放为 c086f94d596cee58c589601899a68cbd917b02b8，range-diff 为 `=`，三文档之外零差异。
- 唯一批准来源：Gemini `msg_6c308312ae8f`（答 `msg_e3fe52da6651`），完整逐条读取；
  仅字段/隔离/恢复文档许可，不批准旧 T-24 交付290128a，新修复仍须精确独立审查和架构审批。
- 范围仅 05 标题v0.6→v0.7及§4.2追加、QUESTIONS追加Q-021、本报告；
  Q017/Q018/Q019/Q020全部旧字节、其它条款/历史、PROGRESS、业务/配置/测试/依赖/锁均保持。
- 维持503/{detail:str}，仅新增静态 `Override publication outcome uncertain`；
  普通detail限确证未发布/已核验可见恢复，新detail限发布后不确定与该局后续隔离请求。
- 进程内集合与同目录最小无秘密标记双层fail-closed，标记存在/坏/不可读均阻断该局
  GET timeline/PUT overrides；不写events/造rev/影响其它只读或game，无自动修复/盲重试/恢复HTTP。
- 仅回滚后dirfsync失败且可见恢复已核验可普通503、不运行时隔离；保留两项故障，
  只保证当前可见、不保证掉电持久；四种备份释放规则完整记录，不毁最后完好副本。
- `wire-v0.6.schema.json` 原样保持，SHA256为
  `4c5c8f0eacdcd79a4f4c1a62d3a5cc546652a67b61c44d74c645ca4310ffcb8f`；T25/T28冻结类型不变。

仓外核验exit0：2份静态JSON、7类响应/隔离情形、4项备份规则、30项正文边界及保护字节断言。
9056f3fe基线的四项初验与diff均exit0：format176文件、ruff通过、mypy58源文件、pytest2390 passed /
62 deselected / 0 skipped（30.06s）；正常commit/rebase后精确tip与实际复验随worker_done。
额外核验材料仅 `/tmp`，不新增仓内测试或依赖；本轮不跑perf60/slow2。
本轮无main租约，不合main/push/PR/清理/派worker；待协调者精确核对后另授合入。
