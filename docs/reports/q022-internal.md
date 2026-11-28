# Q-022 内部裁决历史与最终边界登记（2026-11-28）

- 分支 `guoxiang/central-q017-freeze`；起始分支/main均干净，基线
  `04a369c309edebead2a4ab2d4d049b6bc267848b`，Q021/v0.7已真实合入；精确交付SHA随worker_done。
- 仅追加 QUESTIONS Q-022及本报告；05仍v0.7，机器Schema/PROGRESS、业务/测试/配置/依赖/
  锁/公共入口及全部既有QUESTION历史字节不变，本轮没有main租约。
- Gemini三答依次为msg_99f9fce9c335、msg_1bf96ae6d9fa、msg_388d9a8e9c8c；请求与完整
  后答覆盖次序见Q-022。全局WeakKeyDictionary/ContextVar已撤回，最终仅实例claim/Task身份锁。
- 最终四个跨卡既有文件：engine/game_context.py、engine/game.py、agents/agent_types.py、
  agents/agent_execution.py，仅只读见证/专用失败事实/可选scope与持久owner恢复最小范围；
  BotDriver/base/retry/budget/events/state/store/root/05均不扩，实际实施仍归T-17作者。
- 记录真实engine/连接/局、唯一runtime与provider/context账户is见证、七字段LifecycleBinding、
  子Task不继承持锁权、完整尝试临界区及锁外退避、safe_json/异常图、一次PLAYER_FAILURE/
  安全ToolCalled与内部ToolResult边界，不新增外部query wire或恢复身份。
- 协调者msg_c81c28b49475答msg_db030dca6414限定已确证COMMITTED同逻辑ID只重放失败、
  新ID纠正，不覆盖Q015或虚构跨重启保证；第三处适配由msg_6c2d57c62fe4精确授权。
- 独立 `t17-adaptation-audit/review.md` 仅核准材料diff/AST/哈希，未跑修复源码或pytest；
  最终34原样＋3获准适配，原23 passed/14 failed和F1–F7未关闭历史保持。作者适配37自测
  不等于独立全绿，支撑只补account/binding、不洗攻击，审计额外建议不升级产品规范。
- 强T10/T11/T12/T20回归、最终新SHA独立执行/源码复审/架构终审仍须完成；engine blob
  变化不能再声称T12万局依赖树相同。本轮文档检查不替代这些代码门槛。

提交前轻量核验退出0：三个架构来源/六个只读材料锚点哈希、四文件白名单、七项绑定、
废案撤回、31函数/37实例中34原样＋3适配、内部JSON及既有历史前缀/保护范围全部通过。
四项实际退出均0：format196文件、ruff通过、mypy67源文件；pytest2479通过/62排除
（perf60＋slow2，未跑），git diff --check退出0；未执行T17修复源码或适配探针。
正常提交及对齐当时main后的最终精确tip复验、基线/清洁状态随worker_done，不用旧tip冒称新tip。
仅分支准备待协调者精确核对；不写进度或main、不push/PR/清理/派worker/付费调用，
不跑slow/perf；尚未收到T15真实回执，不记录T15合入完成事实。
