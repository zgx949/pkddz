# Q-018 / item10 中央文档准备（2026-11-28）

以下为原审 `0921c08da85e38876f5db345187e9995f7480957` 的准备时点；本轮合入事实在末尾。

- 分支 `guoxiang/central-q017-freeze`；起始 HEAD 为 Q-017 已合 tip b3b5acf8，工作区干净；
  对齐实际 main `95d8ef265f727e9d67cee92a0e32c14c2e51bd2b`，精确交付 SHA 见 worker_done。
- 批准来源：Gemini `msg_bc99685c007d`，答请求 `msg_91ae41a36d21`；Q-018 仅文档字段批准，
  不能作为 T-17 工具实现完成或其它业务代码认可。
- 范围仅 05 标题 v0.4→v0.5、§3.5 响应说明/成功失败重放示例、§3.6 DUPLICATE 单行，
  QUESTIONS 末尾追加 Q-018 已裁决及 Q-019/Q-020 待答、本报告；其余全部字节含 §5/Q-017
  保持，PROGRESS、业务/测试/config 不改。
- duplicate 为可选 boolean/default false/非 required/非 null；非重放省略，可信 owner
  持久命中只在副本加 true，保留原全部字段/原因、不改缓存或重复扣费/事件/非法机会；
  未缓存预检及错 seat 猜 ID 省略，不泄漏原响应；Pydantic 条件排除该字段并保留 ok。
- 仓库外轻量核验 exit 0：3 份 JSON（Schema 片段/成功重放/失败重放），22 项 Pydantic
  条件序列化/原字段保留/非法值拒绝检查；保护范围、既有 QUESTIONS 与 PROGRESS 逐字不变。
- 准备分支四项均 exit 0：format 152 文件、ruff 通过、mypy 48 源文件，pytest 2233 passed /
  62 deselected / 0 skipped（29.14s）；diff 检查 exit 0。perf 60/slow 2 本轮未跑；最终正常
  commit/rebase 后精确 SHA 及复验随 worker_done，不向仓库加文档测试或冒称工具集成验收。

| 队列/待答项 | 本轮边界 |
|---|---|
| Q-018 文档 | 本分支待协调者精确核对及另授合入；无 main 租约 |
| T-19 | main 已含 95d8ef26 合入记录，该卡仍持租约；最终复验/释放以协调者接报为准 |
| T-20 | 下一支队列，未合入；费用完整性强约束保留 |
| Q-019 / T-24 | 待 Gemini；worker msg_8522b450a611，握手/可信角色/Origin 等缺口 |
| Q-020 / T-28 | 待 Gemini；worker msg_5cc1faf4eb84，命名 Schema 权威源缺口 |

Q-019/Q-020 的协调者正式请求 ID 待后续通知，不指定未来版本或字段；本轮不为两者改 05。
本次只做分支准备，不合 main/push/PR/清理、不派 worker；Q-017/T-25 的代码验收边界保持。

## 本轮 v0.5 唯一租约合入

- 协调者完整核对原三文件 diff、JSON 与保护范围通过；Gemini `msg_bc99685c007d` 为字段批准。
  原审 2233/62 与 22 项序列化核验属作者证据，协调者另查保护范围/JSON/diff，不冒称重跑全仓。
- 本次正式派工确认 T-20 最终复验成功并释放租约，继而授中央唯一租约；实际干净 main 为
  `dc736c873a26679e638c9e8cb386176200146a15`。原审单笔等价重放为
  `f033d6b3926d0e8bca405d1302212404244734b0`，range-diff 为 `=`，原三文档逐字节相同。
  05 blob 为 `f5754262b8d0c5e765c303c1559e17e2f4c76caa`，本轮不再改字段/示例或其它条款。
- 额外仅 Q-014 补已核实 T-20 事实、Q-019/Q-020 保留历史后补裁决来源及下一阶段说明，
  加唯一非 T PROGRESS 行和本报告；T-12/T-19/T-20 代码、根导出及原进度完整继承 main。
  T-20 作者最终预算61/兼容52/agents245/全仓2390及根探针通过，不冒称本文档 worker 专属重跑；
  budget 已改变，不声称当前树与 d089f55 万局等价，不重跑 perf60/slow2。
- Q-019/Q-020 新批准为 Gemini `msg_eeacda60113e`（答 `msg_d603d01541b7`）；v0.6 权威 Schema
  须另任务准备、精确核对及另授合入。本任务只完成 v0.5，不放行未合类型或未审业务。
  本轮精确记录 tip、实际快进、分支/main 复验及租约释放在发生后随 worker_done 给出。

记录提交 `c92b8f1ede9cffa2f08896460db7c092f4e03d95` 的分支已实际完成四项：format 174
文件、ruff 通过、mypy 58 源文件、pytest 2390 passed / 62 deselected / 0 skipped（32.52s），
全部 exit 0；保护范围/3 份 JSON/22 项序列化与 diff 检查均 exit 0。唯一新增进度为
`docs/PROGRESS.md:35`，原前 34 行逐字保留；默认 perf60/slow2 本轮未跑。
本次只补上述已发生结果；最终记录提交及其分支/精确 ff-only 后 main 复验在发生后随
worker_done 给出，不预写未来检查或自引用 SHA。
