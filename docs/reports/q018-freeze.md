# Q-018 / item10 中央文档准备（2026-11-28）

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
