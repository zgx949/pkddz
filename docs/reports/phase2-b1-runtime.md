阶段 2B1：持久生命周期、提交后通知与单主 RuntimeRegistry
========================================================

本记录为事项47作者交付，任务 `task_97384aa4f7b4`、dispatch
`ctx_9cfca8466d81`，工作区
`/Users/lefthand/orca/workspaces/pkddz/runtime-registry-b1`，分支
`guoxiang/runtime-registry-b1`。作者未取得 main 写权，未修改 main、push 或建 PR。
完成实现不代表独立复核关闭或最终架构认可；后续仍需独立复核、Gemini 终审和协调者
另授 main 租约。B2、C、在途 BaseAgent 控制、serve、中央 Q026 均未实现。

授权来源已完整读取：`gemini-phase2-b1-ruling.md`（msg_5aa961682e7b）、
`gemini-phase2-b1-clarification-request.md`、
`gemini-phase2-b1-supplement-ruling.md`（msg_a2ef1bb36e65）、
`gemini-phase2-b1-helper-move-ruling.md`（msg_c03b9c6c3ff4），均位于
`/Users/lefthand/.orca/bots/bot/`。项目/祖先目录未发现 AGENTS.md；已读取 05、06
和 pyproject 约束。原两处冲突由补裁定解决，没有由作者默选实现口径。

所有新证据位于 `/tmp/phase2-b1-runtime-ctx_9cfca8466d81/`（下称证据目录）。
该目录独立保留命令 JSON、原始 stdout/stderr、测试 SQLite/文件、失败历史、环境与
复跑脚本；未清理旧资源。每份执行 JSON 都含真实 `argv`、`cwd`、开始执行时的完整
`HEAD`、`exit`、单调 `wall` 秒数。`command-index.json` 汇总这些记录。
最终含本报告的精确 tip、父链、clean、最终实跑和批准路径 mode/blob 以
`final-receipt.json`、`approved-blobs.json` 为准，避免报告自引用自身提交 SHA。

实现的核心行为如下。

- GameEngine 原三位置参数兼容，只加 keyword-only `after_commit`，包根只加
  `AfterCommit`、`SuspendCause`。suspend/resume/fault 在引擎锁内先对比真实
  load_state 与已有整个 state，不先覆盖缓存；严格 int 回合号、可信 Seat、当前
  turn/seat/status/cause 检查。detail 先 redact 再截断200字符，错误静态安全。
  同回合 SUSPENDED suspend、PLAYING resume 零写零通知；fault 只准当前 PLAYING
  座位，复用既有阵营判罚。原 T10 owner 重放、Q022 输入失败顺序保持。
- 全部七个实际写入口统一 `_commit`；SQL 事务成功且事件非空后，在释放引擎锁前
  同步入 deque 并 create_task，提交到排队/启动间没有 await。一个实例串行排空
  task 保持提交顺序，实例 task 集合和 done callback 收尾。所有业务写入口直接
  返回，公开 drain_notifications 仅在全部工具/引擎锁外调用，内部 shield。
  普通异步或同步抛错的通知回调均记录静态日志并继续后续队列，已提交 SQL 不回滚、
  业务不重跑。为保证通知确为真正提交，拒绝尚未提交的外部嵌套事务。
- 不增加 outbox、schema 或跨资源事务。SQLite 与 WS 不原子；通知进程内有限，进程
  崩溃后的历史由 HTTP/SyncHub EventJournal 补齐。回调不得依赖调用方持锁状态；
  drain 是外层退出所有锁后的收尾接口。
- open_existing_track_database 使用公开 SQLite URI `mode=rw`，绝不创建缺库；保留
  Row factory、foreign_keys/WAL/recursive_triggers，校验当前 SCHEMA_VERSION 和
  四核心表。完全不 migrate，校验前后 dev/ino/nlink，复用可信工厂 token、规范路径
  与硬链接策略。open_track_database 原建库和迁移行为未改。
- RuntimeRegistry 接管可信 BoundDatabase，整个活体周期持 runner_lease，close 在
  通知收尾后释放租约和连接。flock 只约束协作 pkddz，不宣称阻止手工 sqlite。
  按 game_id 缓存唯一 GameRuntime/engine/tools，工具 claim_runtime 拒双 owner，
  逐席固定 session，当前回合唯一 TurnRuntime/TurnBudget。新回合草稿不提前创建
  可变账户，真实新回合才切换；进程内桥和 T22 使用同一个工具锁及16/2/OffTurn10。
- LifecycleBinding 七个字段的实际引用有逐 is 测试；RuntimeToolLifecycle 只委托
  持久引擎，不操作预算。DEALT 可 start；首次附着只准干净 PLAYING；预启动
  SUSPENDED、中段工具事实、当前回合 LLM 审计和缺原时刻的不完整审计均 fail-closed
  GameBoundaryError/409。终局可读取状态，手动写控制拒绝。
- 每局 control_lock 与既有 tools.acquire_lock 串行核验；手动 suspend 先冻预算再
  写引擎，记录 manual_suspension_seq；resume 核验末尾 seq 所有权，先写引擎再恢复
  原账户。SQL 失败保持正确预算/所有权，重复幂等，非本控制器拥有的暂停拒绝。
  不读取或操纵 BaseAgent 私有字段，也不启动驱动。
- AppExtensions 只增可选 on_hub，保留旧位置构造；create_app 产生唯一真实 hub 后
  显式调用绑定。相同 hub 重绑定幂等，不同 hub 拒绝。通知走实际 app 的
  publish_committed，没有第二个运行时 hub 或全局检索。

结构上限先真实失败再按批准修复。基线 game.py 为400行，初版约513行，原
`rules-initial.log` 的 file_length 失败原样保留；未压空行或加规则例外。
获 msg_c03b9c6c3ff4 后，将 `_failure`、`_owner`、`_event_owner`、
`_require_playing`、`_validate_seat`、`_validated_play`、`_presentation`、
`_submission_tool`、`_budget_forfeit` 和三项配套常量等价移至 game_events.py。
与81606f1基线逐 AST 比较（不计位置属性）完全相等，见
`helper-equivalence-final.json`，序列化 AST SHA256 为
`fd66d3ed9f279e1ba7f0410fb0cc9787135461567e934ac6623872b24ae66f18`。
最终 game.py 398行、game_events.py 235行；无反向 import、新生产叶、新公共 helper
出口或规则豁免。GameEngine、生命周期和通知队列仍完整位于 game.py。

以下测试使用本机真实 SQLite、正式 FastAPI/T22 MCP、真实 TCP HTTP/导演 WS、
本地 PCM/JSON、注入假时钟；没有成功桩替代这些路径。

| 验收项 | 可复跑测试入口与见证 |
| --- | --- |
| 七字段身份、唯一 engine/tools/账户、双 owner | tests/server/test_runtime_registry.py 的 seven_identity、new_turn、other_task |
| 全生命周期跨进程租约、缺库、URI特殊字符、硬链接 | tests/tournament/test_existing_database.py；registry 活体时独立子进程 blocked、释放后 acquired |
| 检查后删文件竞态零新建 | 同文件 delete_race，独立进程通过公开 sqlite3.connect audit 事件在真实 C open 前删临时库；mode=rw 原生报错且文件仍不存在，无猴子补丁 |
| 空/旧/未来 schema 不迁移 | 同文件 wrong_schema/empty_or_incomplete，原 user_version 与 sentinel 表保留 |
| 两局并行隔离、同局16/2/10共享与可重入锁 | tests/server/test_runtime_registry.py、test_runtime_protocols.py；官方 MCP ClientSession + uvicorn TCP + HTTP + 真实 PlayerToolBoundary |
| 生命周期拒绝、幂等、外部追加与同长度前缀漂移 | tests/engine/test_game_lifecycle.py，非法类型/回合/座位/状态/cause、detail脱敏与零写 |
| 手动预算冻结、恢复、归属与重启拒绝 | tests/server/test_runtime_registry.py，精确假时钟、SQL rollback、无主暂停/中段/UNKNOWN/不完整审计拒绝 |
| 七写者 SQL 后 WS 仅新seq、重放/回滚零通知 | tests/engine/test_commit_notifications.py 与 tests/server/test_runtime_notifications.py，两真实导演逐seq对齐SQL，关闭握手后断言无额外消息 |
| 首await取消、drain取消、外层工具锁、串行失败继续 | 同上；首await取消另经真实导演WS验证，回调可重取工具锁，通知自身同步/异步错误不影响后续 |
| 回调失败 SQL保留与EventJournal追平/重连 | test_runtime_notifications.py，真实SQLite重读、下一通知补齐前缀和重连HTTP历史/后续WS |
| ShowTimelineSource/MediaRegistry同rev刷新 | tests/server/test_runtime_show_refresh.py，真实编译保持rev1、seq增至8、overlay暂停事实、WAV/包络可读且不造覆盖JSON |
| 原T10/Q022/input_failure及邻界 | 完整 tests/engine tests/tournament tests/server tests/agents，包含原tests/agents/test_tools*与SDK离线回归 |

精确源码/测试提交为 `ce4b85569d3987e06594e6d239716b7b2ba23d06`，父提交是
实际 main `81606f1d1ccaf2aed8912a228db496cd689c2d85`。正常 `git rebase main`
exit0、up-to-date，`range-diff.log` 为 `ce4b855 = ce4b855`，未改 main。
本报告另作正常提交，最终 tip 的全部强制门槛还会在报告提交后执行，以最终回执
记录真实完成事实；此处不提前声称尚未运行的最终 tip 命令通过。

在精确 ce4b855 上作者亲跑如下，cwd 均为本工作区。命令中的 `V` 表示证据目录的
`venv/bin/`；JSON保留完整绝对 argv，而非这里的可读缩写。

| 命令 | exit | wall秒 | 实际结果 |
| --- | --- | --- | --- |
| V/ruff format --check | 0 | 0.0831 | 376 files already formatted |
| V/ruff check | 0 | 0.0224 | All checks passed |
| V/mypy src | 0 | 1.1385 | 129 source files |
| V/python -m pytest tests/engine tests/tournament tests/server tests/agents tests/test_code_rules.py tests/test_layering.py --basetemp=证据目录/committed-regression-data | 0 | 65.1204 | 2885 passed、4 deselected、1既有 google-genai unknown MediaModality warning |

失败历史完整保留：首轮引擎通知测试因直接 pytest 控制台路径缺少 tests namespace
而 collection exit2，改用标准 `python -m pytest`；首轮 mypy 的 LlmCall 属性访问
错误已修；file_length 与本卡长测试函数、导入/格式及 subprocess lint 原失败均保留。
新协议测试两项初始预期误认为额度耗尽会直接产生判罚/is_error，真实冻结T22路径
是静态503/MCPError，已按既有实现修正本卡预期；未改原测试。Show新测试最初发生
两种fixture模块导入产生不同合成认证值，改用真实config.auth.token；其后过严断言
把正常 `.g_test.lock` 当作覆盖文件，改为检查未生成 g_test.json。首轮四目录实跑
2835通过、仅该本卡断言失败；日志保留，期间编辑源码导致 pytest traceback展示行
与执行断言不一致，该轮不作为精确tip成功证据。最终稳定ce4b855整组已重新亲跑。

保护证据覆盖白名单外全部492个基线 tracked mode/blob，含所有 agents、其它冻结
引擎叶、store/show/tts/CLI、冻结server叶、web、规则检查器、中央文档、pyproject与
锁，逐项未变。原事项40、阶段A和T21旧证据共25目录、246779项，前后manifest
SHA256都为 `314682a378f336a7eb8cec3e2c6115752a7863c580992cea8bf8405b5958b085`；
明细见 `old-evidence-before.json`、`old-evidence-after.json`、`protected-tracked.json`、
`protection.json`。最终tip会再核验一次，原来源文件hash见 `sources-final.json`。

本轮未运行生成器，采用批准的三产物逐字节保护（与81606f1比较）：types.ts
SHA256 `6171639d9a2cc140d22a89acd9b3a36fa1051d21aaf04eacae5456f30bb3ee95`，
contract-samples.ts `53a7ab0bf7230f3096f9f2a872490ec97d5aa8c2d671bcddf437d2251012c45c`，
contracts.schema.json `bca399751e3ab929a661702769322def8b3cafbd7de658e88abbc262c738d7ae`。
wire schema 及其它来源包含在492项保护中。未改删旧日志，也未为变绿改原断言。

独立复跑可在精确最终tip的任意独立checkout执行：

```sh
python3 /tmp/phase2-b1-runtime-ctx_9cfca8466d81/rerun.py /tmp/phase2-b1-rerun-UNIQUE /absolute/path/to/checkout
```

脚本拒绝已存在输出目录，基于原锁创建独立环境，依次跑冻结依赖安装、格式、ruff、
mypy、上述四目录加rules/layering、diff和三产物字节核对，保存每条真实命令回执。
本轮没有复用他人实跑冒充作者实跑；旧日志只作保护来源，不当作本卡测试结果。
没有读取真实凭据、访问模型、付费/live/slow/perf、GUI、探测旧锁或唤醒其它代理；
本卡租约测试仅对新造临时库作明确要求的跨进程互斥验证。
不宣称 M4/M5、AC12、3D/OBS 或真实模型验收完成。
