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

| 验收项                                           | 可复跑测试入口与见证                                                                                                                      |
| ------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------- |
| 七字段身份、唯一 engine/tools/账户、双 owner     | tests/server/test_runtime_registry.py 的 seven_identity、new_turn、other_task                                                             |
| 全生命周期跨进程租约、缺库、URI特殊字符、硬链接  | tests/tournament/test_existing_database.py；registry 活体时独立子进程 blocked、释放后 acquired                                            |
| 检查后删文件竞态零新建                           | 同文件 delete_race，独立进程通过公开 sqlite3.connect audit 事件在真实 C open 前删临时库；mode=rw 原生报错且文件仍不存在，无猴子补丁       |
| 空/旧/未来 schema 不迁移                         | 同文件 wrong_schema/empty_or_incomplete，原 user_version 与 sentinel 表保留                                                               |
| 两局并行隔离、同局16/2/10共享与可重入锁          | tests/server/test_runtime_registry.py、test_runtime_protocols.py；官方 MCP ClientSession + uvicorn TCP + HTTP + 真实 PlayerToolBoundary   |
| 生命周期拒绝、幂等、外部追加与同长度前缀漂移     | tests/engine/test_game_lifecycle.py，非法类型/回合/座位/状态/cause、detail脱敏与零写                                                      |
| 手动预算冻结、恢复、归属与重启拒绝               | tests/server/test_runtime_registry.py，精确假时钟、SQL rollback、无主暂停/中段/UNKNOWN/不完整审计拒绝                                     |
| 七写者 SQL 后 WS 仅新seq、重放/回滚零通知        | tests/engine/test_commit_notifications.py 与 tests/server/test_runtime_notifications.py，两真实导演逐seq对齐SQL，关闭握手后断言无额外消息 |
| 首await取消、drain取消、外层工具锁、串行失败继续 | 同上；首await取消另经真实导演WS验证，回调可重取工具锁，通知自身同步/异步错误不影响后续                                                    |
| 回调失败 SQL保留与EventJournal追平/重连          | test_runtime_notifications.py，真实SQLite重读、下一通知补齐前缀和重连HTTP历史/后续WS                                                      |
| ShowTimelineSource/MediaRegistry同rev刷新        | tests/server/test_runtime_show_refresh.py，真实编译保持rev1、seq增至8、overlay暂停事实、WAV/包络可读且不造覆盖JSON                        |
| 原T10/Q022/input_failure及邻界                   | 完整 tests/engine tests/tournament tests/server tests/agents，包含原tests/agents/test_tools*与SDK离线回归                                 |

精确源码/测试提交为 `ce4b85569d3987e06594e6d239716b7b2ba23d06`，父提交是
实际 main `81606f1d1ccaf2aed8912a228db496cd689c2d85`。正常 `git rebase main`
exit0、up-to-date，`range-diff.log` 为 `ce4b855 = ce4b855`，未改 main。
本报告另作正常提交，最终 tip 的全部强制门槛还会在报告提交后执行，以最终回执
记录真实完成事实；此处不提前声称尚未运行的最终 tip 命令通过。

在精确 ce4b855 上作者亲跑如下，cwd 均为本工作区。命令中的 `V` 表示证据目录的
`venv/bin/`；JSON保留完整绝对 argv，而非这里的可读缩写。

| 命令                                                                                                                                                                     | exit | wall秒  | 实际结果                                                                    |
| ------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ---- | ------- | --------------------------------------------------------------------------- |
| V/ruff format --check                                                                                                                                                    | 0    | 0.0831  | 376 files already formatted                                                 |
| V/ruff check                                                                                                                                                             | 0    | 0.0224  | All checks passed                                                           |
| V/mypy src                                                                                                                                                               | 0    | 1.1385  | 129 source files                                                            |
| V/python -m pytest tests/engine tests/tournament tests/server tests/agents tests/test_code_rules.py tests/test_layering.py --basetemp=证据目录/committed-regression-data | 0    | 65.1204 | 2885 passed、4 deselected、1既有 google-genai unknown MediaModality warning |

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

事项47定向修复：关闭准入 R1 与报告格式 R2
------------------------------------------

本次追加属于任务 `task_589790facaa4` / dispatch `ctx_f4521820e6ab`，从原精确
`92ebdb822a8d762099bb4236cda008c43b5c31f8` 正常追加提交，未 reset/amend/main。
源码和新测试提交为 `8f3c11812de71ec7e26277c04412d2578469a344`，其直接父提交是92eb。
本段之前的报告正文仅由冻结 web 锁内 Prettier **3.10.1** 机械排版，语义及旧失败
完整保留；格式化后与独立提案 `author-report.prettier.md` 逐字节相同，证明见本轮
`report-mechanical-proof.json`。本次没有重新解释或覆盖独立报告的结论。

已完整读取独立 `/tmp/phase2-b1-independent-92ebdb8/review.md` 的发现、并发前提、
有限保证、命令附录和全部原失败/修正证据。独立审查亲跑原专项89、四目录加规则2885
和独立30通过，但另有有条件P2关闭缺陷R1及P3格式失败R2，原轮不能当整卡无阻塞。
这些数量归属原独立审查者；本段后面的新执行记录属于作者本轮，不能相互冒称。

本轮所有新脚本、环境、缓存、输入副本、SQLite/帧和命令日志只写
`/tmp/phase2-b1-close-fix-92ebdb8/`（下称 F）。`F/commands/*.json` 逐条保存真实
argv数组、cwd、开始时完整HEAD、exit、单调wall及隔离环境；同名log保存原始输出。
`command-index.json` 为索引，`final-receipt.json` 为包含完整本报告的最终精确tip、
父链、clean、门槛结果和保护汇总，`approved-blobs.json` 为三条授权路径的mode/blob。
最终SHA由该回执记录，不在报告内部自引用自身提交。

先保留并复现原失败。将独立 `test_shutdown_regression.v1.txt` 字节不变复制为
`F/mapped/test_shutdown_regression.py`，仅把同目录 conftest 的工作区路径机械映射到
本作者工作区；原测试输入与核心 `assert results==[None,None],results` 一字未改。
在旧clean92eb上亲跑 `original-core-92eb`，exit1，原样得到
`[RuntimeError('dictionary changed size during iteration'), None]`。这是实际公开
create_app唯一hub排空await与首次另一局准入的竞态，没有私有篡改或B2驱动前提。

独立后添诊断原件的成功后SELECT会自然遇到已关闭连接，因此只在F新副本中安全捕获
sqlite3.ProgrammingError并记录closed，再以真实独立进程检查runner_lease。改动仅为
诊断，逐行diff见 `commands/diagnostic-adaptation-diff.log`，核心原断言原样保留。
同一诊断在旧92eb仍exit1，记录 connection_open=true、lease_after_close=blocked；
工作树修复后核心副本和诊断副本均通过，诊断为 connection_closed=true、lease为
acquired。旧输入、旧失败日志、独立原件均未改；后续精确新tip还会以相同副本执行。

R1修复仅改既有 server/runtime_registry.py。状态从开放单向进入 closing，再进入
closed；首次close在第一个await前设置关闭准入标志，registry.game、session和
bind_hub都拒绝，包括缓存局与首次另一局，不再在排空窗口主动接纳新runtime。
实例专用关闭锁序列化并发close，进入后再次检查closed，故后到的close和重复close
共享安全结果；该锁不取代或嵌套任何PlayerTools/引擎执行锁。通知仍按原公开drain
在所有工具/引擎锁外等待，未改冻结通知队列或生命周期/预算契约。

取消close或取消正在等关闭锁的调用者，不重开准入、不回滚关闭意图，不取消已启动
通知；持锁者正常退出该次等待后释放专用关闭锁，真实连接与runner_lease仍由运行时
持有，可由下一次close继续排空。一个并发等待者取消不取消另一个关闭任务；全部
等待者取消也可重试。成功路径先真正关闭SQLite连接，再释放runner_lease，最后
标记closed；三步间没有await，不提前释放租约或把未完成状态标为关闭。

可信关闭前提明确如下：调用方必须先停止持续产生业务调用，排干所有已准入的入口，
包括已经取得或仍等待工具锁的HTTP/MCP/进程内调用以及手动控制，再调用close；
已提交的有限完成通知可由close按原drain接口收尾。registry准入门不能追溯撤销
此前交出的GameRuntime、PlayerSession或裸engine引用，它们在连接实际关闭前仍可能
直接提交，持有这些引用的可信调用方同样必须遵守停止写入/排干入口的前提。
本修复不自动等待这些业务任务、不探查私有锁、不强杀或取消BaseAgent，不提供任意
仍运行写者/无限阻塞回调下的原子关闭。原独立观测的AfterCommit主动抛CancelledError、
停机/进程崩溃及有限通知保证保持原归属，本轮没有修改其契约或冒称永不漏发。

新增 `tests/server/test_runtime_close.py` 七个必要邻界均在真实SQLite和create_app
实际唯一hub上执行。只门控真实ASGI导演send的时点，放行后仍经过生产SyncHub、
SocketSender和Starlette WebSocket发送完整帧，逐字典对齐持久SQL事件，不以成功桩
代替扇出；连接关闭后用新的可信已有库连接验证SQL未丢，再以独立进程见证lease
acquired。覆盖关闭排空时首次读另一局及session拒绝、双并发/重复close、单个close
取消后准入持续封闭与租约保留可重试、并发等待者取消、全部等待者取消，以及已暴露
session的已开始调用由可信上层先await完再关闭。最后一项还验证关闭后旧session领域
拒绝、旧engine因真实连接关闭而ProgrammingError，均没有自行重开连接能力。

作者本轮工作树已亲跑：新关闭7通过、原核心和安全诊断2通过、字节不变的原独立
30通过、rules/layering42通过、ruff与mypy通过。这些工作树记录开始HEAD仍为92eb，
并不冒称旧clean源码成功；仅前述显式旧clean复现发生于修改之前。最终含完整报告tip
将另外亲跑原核心/诊断、新7、原独立30、原专项89、四目录加rules/layering、格式、
ruff、mypy、锁内Prettier和diff，以F最终回执为实测完成事实。旧92eb的作者默认
**4691 passed / 65 deselected** 仅按原证据诚实复用，本轮不重跑或宣称新tip默认实跑。

R2旧clean报告的Prettier --check exit1也在F亲跑保留。F中只复制原冻结web的
package.json/package-lock.json，独立npm ci --ignore-scripts装配工具，确认Prettier
为3.10.1，再用该工具机械格式化本卡报告和追加文字，最终--check必须通过；未修改
web/锁或用独立提案覆盖旧报告全文。`report-original-formatted.md` 保留追加前的机械
格式化正文，静态检查逐字节核对其仍为最终报告前缀，并核对原独立30及核心副本hash。

保护从修改前建立：原独立32根295027项与其旧manifest逐项一致；另完整加入独立审查
自身目录，F本轮初始共33根337353项，manifest SHA256为
`fa7e87e8dc91a71d349dac7f9d227867e0396448246bbe86d3226ecd96d10f70`。
旧32根包含本作者工作区，因此最终检查明确只允许此次授权的registry.py、本卡报告、
新增test_runtime_close.py及必要父目录元数据变化，不把这些授权源码编辑伪称零变化；
其它508个92eb tracked mode/blob逐项保护，旧证据目录、来源和新增独立报告原件全树
保持。详细差异分类、前后hash和三生成物与92eb/816字节保护见F的protection、static
及最终回执。engine队列/helper、_lease工厂、根/app元数据和原89测试文件全部保持
92eb blob；GameRuntime与Registry未改方法另以AST逐项等价核验。

复跑入口为F中的 `reproduce.py`，传入全新输出目录和已有最终tip checkout；它复制
本轮已映射输入、建立独立环境与缓存，执行上述定向门槛及锁内Prettier，保存全部
argv/cwd/HEAD/exit/wall，不复用旧输出或清理旧资源。诊断适配diff和原断言hash均单列。
本轮不写main、Q026/中央文档、agents/store或其它冻结路径，不push/PR/helper/GUI、
唤醒代理、探测旧库锁、付费或真实供应商/live/slow/perf，不夹B2/C/serve。
作者只提交定向修复供原独立审查者复验，不自行宣布R1/R2独立关闭或Gemini最终认可。

阶段2B1最终源码认可与唯一串行合入记录
------------------------------------

协调者在任务 `task_ec06465ef709` / dispatch `ctx_de1eae1fd2f4` 明确授予本轮唯一
main合入租约、本报告及PROGRESS唯一事实行写权；授权来自协调者，不由架构消息
自动产生。本轮起始作者分支为干净 `956f2f29e0f8d148fbfc7970519e01bd1c34ceb5`，
实际main工作区 `/Users/lefthand/pkddz` 为干净
`81606f1d1ccaf2aed8912a228db496cd689c2d85`。正常rebase main为up-to-date，
原四笔range-diff全部等价，未改写既有提交。

原独立审查者在 `/tmp/phase2-b1-rereview-956f2f2/review.md` 已对精确956完成R1/P2
及R2/P3独立关闭，声明的可信关闭前提内未发现新阻塞；其亲跑原核心和安全诊断2、
作者新关闭7、另增有限关闭邻界4、原独立30、原专项89和四目录加规则2892/4，以及
实际HTTP/MCP/WS/SQLite/Show链路。上述为原独立审查者实跑，本轮按18批准代码/
测试mode/path/blob逐项等于956及main未变的条件诚实复用，不冒称本轮重跑这些单独
探针；原89仍包含在本轮必要定向套件。原92eb作者默认4691/65仅保留原SHA历史归属，
本轮不运行或声称最终新tip默认全仓实跑。

Gemini响应 `msg_b33addd1fc22`（请求 `msg_b2aea0bb9a66`，只读来源
`/Users/lefthand/.orca/bots/bot/gemini-phase2-b1-final-ruling.md`）已整卡源码终审
认可精确956无阻塞，确认7根导出、helper等价搬移、R1关闭准入及R2格式闭环。
这是只读源码认可，Gemini没有亲跑测试，不能归入作者或独立实跑。

有限保证继续完整保留：普通非取消Exception仅记静态日志、不回滚SQLite、不终止
后续通知；AfterCommit回调自身主动CancelledError终止本次drain任务，剩余通知依赖
后续业务提交或导演重连时经EventJournal补齐。close调用方必须先停持续写者并排干
所有已准入入口，含已交出的runtime/session/engine引用，再收尾有限已提交通知。
SQLite与WS非跨资源原子，无outbox，不承诺进程崩溃永送达或任意持续写入下原子关闭。

本轮只追加本报告最终事实及PROGRESS末尾唯一阶段2B1事实行；956原报告完整字节
前缀、PROGRESS原完整前缀和全部历史失败保留。全部18批准代码/测试mode/path/blob
必须保持956精确相等，相对main816最终范围严格为B1原19路径加PROGRESS共20路径。
其它既有tracked对象、中央05/06/QUESTIONS/Q021、锁和三生成物冻结；没有额外根出口、
规则例外、代码/测试/常量修订，也不代写后续Q026。

本轮唯一新证据目录为 `/tmp/phase2-b1-approved-main-ctx_de1eae1fd2f4/`，其
`receipt.md`、`receipt.json` 记录最终完整SHA/父链、分支与main的真实argv/cwd/
开始HEAD/exit/单调wall、18批准blob、全部范围/保护/旧前缀/来源hash，以及即时main
确认、实际 `git merge --ff-only` 输出、前后SHA和双clean。该仓外回执作为最终已合
事实及明确释放本轮唯一租约/报告/PROGRESS权的记录，不为自引用SHA重复制造文档
提交，也不在合入前预写未来成功。本轮最终文档只作一笔正常提交。

必要门槛在最终含本段的精确HEAD上先于分支实跑；仅分支全部通过且即时main仍816/
clean/祖先关系成立、唯一写者条件保持时才执行精确完整已测SHA的本地ff-only。
合后实际main同SHA再次实跑四目录加rules/layering、ruff format/check、mypy、锁内
Prettier3.10.1仅本报告、diff、18blob/范围/保护和三生成物对816字节核验；全部
实测结果由仓外回执据实封存。两侧使用本轮独立venv及UV/MYPY/ruff/pytest/
Hypothesis/TMPDIR缓存，验证实际导入路径来自各自checkout，不写旧环境或依赖锁。
本轮不运行gen，采用终审批准的三产物byteproof，不跑无关全仓或GUI。

读写验证前已建立38根449212项的本轮保护快照，SHA256为
`1e9e0c71bd90bb793ff4de277b66b2c44252a287334668fdcb6b4a9137f3e498`，并逐项确认
原独立35根与其旧收尾manifest相等；额外加入R全树、最终裁定和main工作区。
main Git管理目录因正常提交/ff-only而明确排除，非tracked旧资源/缓存仍作清单保护。
最终核验将作者工作区授权报告/PROGRESS及父目录元数据、main实际获批20路径和必要
目录变化单列，其余旧证据、E/R、作者原两证据目录和来源保持不变，不冒称授权工作区
全树零变化。没有覆盖任何旧日志/命令JSON/报告或cleanup旧资源。

完成回执后明确释放唯一main租约及本报告/PROGRESS权；事项47由协调者据实际完成
另标Done，随后Q026中央单一写者另派，B2/C/serve仍不自动启动或转授。无push/PR/
helper、GUI、唤醒、探旧库锁、真实供应商/付费/live/slow/perf，不宣称M4/M5/AC12/
3D/OBS完成。
