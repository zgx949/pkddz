# Q-019 / Q-020 v0.6 文档与权威 Schema 准备（2026-11-28）

- 分支 `guoxiang/central-q017-freeze`；起始分支/main 均干净，基线
  `cf967a78d0498b2911400c05acee109156cb96f2`；精确交付 SHA 随 worker_done，避免自引用。
- 唯一批准来源：Gemini `msg_eeacda60113e`（答 `msg_d603d01541b7`），逐条完整读取；
  架构师只读，本文档/Schema 验证为本 worker 实跑，不宣称未审 T-24/T-25/T-28 实现完成。
- 范围仅 05 标题 v0.6、§4.3/§5 新增契约，QUESTIONS 的 Q-019/Q-020 追加记录、
  `docs/schemas/wire-v0.6.schema.json`、本报告。Q-017/Q-018 和全部其它旧字节保留；
  PROGRESS、业务、测试、配置、依赖/锁、公共入口未改。
- 自包含 Draft 2020-12 / `urn:pkddz:wire:v0.6`，六命名出口、81 定义、145 个本地引用；
  真实 TypeAdapter(Event) 的32定义逐项相同、十类真实事件对照通过，联合 wrapper 明确要求
  type 判别标签。RefereeView 未复制，仍须 T-28 从真实 TypedDict 只读导出。
- Schema SHA256：`4c5c8f0eacdcd79a4f4c1a62d3a5cc546652a67b61c44d74c645ca4310ffcb8f`。
- 现有 Ajv 8.17.1（strict/strictNumbers）元 Schema/81 定义编译及引用解析通过；
  865 例＝141 正例/724 反例，覆盖12轨、6编辑、4消息、必填/extra/null/bool/枚举/数值边界；
  另21个非有限运行值、7个非法/溢出 JSON 拒绝。不新增依赖，不用任意巨大上限冒充有限数。
- 65 次语义检查、37 个真实正常终局事件前缀，含暂停/双 PASS/空手/王炸14；原 Q-017
  零时长及判负样本通过，20203 个半毫秒点正反 seek 一致。14 个结构可过但语义不合法
  的反例已演示；正文/$comment 明确分工，不把普通 Schema 当成全部语义/真实模型验收。
- 仓外生成/核验脚本及样本留在 `/tmp`；未以未审业务模型充当契约源，未新增仓内镜像测试。

四项初验及 diff 均 exit 0：format 175 文件、ruff 通过、mypy 58 源文件、pytest 2390 passed /
62 deselected / 0 skipped（27.23s）；正常 commit/rebase 后精确 tip 及实际复验随 worker_done。
本轮 perf60/slow2 未跑；仅分支准备，待独立 Schema/文档精确复核及另授 main 租约。
不合 main/push/PR/清理/派 worker；T-28 须等机器文件实际落 main 才放行最终确定性生成。
