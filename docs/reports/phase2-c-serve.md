# 阶段 2C：显式本机服务、同源构建与可信停机

作者任务 `task_e8bbcaaeba1d`，dispatch `ctx_edcb615bd7b7`；工作区
`/Users/lefthand/orca/workspaces/pkddz/serve-same-origin-c`，分支
`guoxiang/serve-same-origin-c`。实际基线/main 是
`c4189785f93ade2019227731ea66dfbca347979d`。源码与测试正常提交为
`ecd09fcf2e348b6113ba25544ad114e039e02fb6`，直接父提交为上述基线；正常
`git rebase main` 为 up-to-date。本报告另作正常提交，最终精确 tip、父链、
range-diff、clean 与实跑结果由仓外最终回执给出，避免报告自引用自身 SHA。

本卡不写 main、中央文档、README、锁或其它并行分支，不 push/PR；作者交付仍须
独立复核、Gemini 源码终审及协调者另授唯一 main 租约。没有启动用户真实长期服务、
云 TTS、SDK/模型、付费、live/slow/perf、OBS、原生前台或 3D 验收，也没有 helper。

## 授权、来源与变更边界

完整读取项目适用 05/06、pyproject、B1/B2 报告、Q-026 和六份 C 原文；未发现适用
AGENTS.md。原文位于 `/Users/lefthand/.orca/bots/bot/`：

| 原文                                        | 架构响应 / 请求                     |
| ------------------------------------------- | ----------------------------------- |
| gemini-phase2-c-ruling.md                   | msg_1880a91b7cb5 / msg_d9da81db694e |
| gemini-phase2-c-design-request.md           | 被原裁定接纳的完整验收矩阵          |
| gemini-phase2-c-clarification-request.md    | 工厂参数、早停与 CLI PID 三项补问   |
| gemini-phase2-c-supplement-ruling.md        | msg_4ad3ae789a13 / msg_da43209679d7 |
| gemini-phase2-c-second-supplement-ruling.md | msg_65a4687e0121 / msg_8581566db323 |
| gemini-phase2-c-clock-supplement-ruling.md  | msg_d0f86d28db39 / msg_ebad3fbbbc30 |

六份完整 SHA256 在证据目录的 `complete-sources-seal.json`，每次范围验证均复核。
后续补裁定正式替换原冲突句，未由作者默选 DTO、信号处理或放宽既有边界。

生产范围恰为五个新叶 `_serve_cli.py`、`server/serve_config.py`、`serve_static.py`、
`serve_lifespan.py`、`serve.py`，原批准的 CLI/registry 窄改，及第二补裁定追加的
`engine/observation.py`、`server/referee_models.py`、`referee_store.py` 三处。
时钟补裁定只扩 `GameRuntime.__init__/context` 和同文件两个 helper；其它既有 AST
保持不变。`verification-latest.json` 核验这五个生产基线改动、下述一条旧 CLI 占位
预期迁移，及其余 **519** 个基线 tracked 文件 mode/bytes，逐项检查 CLI 其它 AST、registry 其它方法、观察出口默认守卫、
Snapshot 末尾字段与精确转发。server 根、agents/T21 SDK、store/tournament/show/tts、
规则检查器、中央、web 和锁均冻结。

唯一新增例外是 `_serve_cli.py` 的直接 `os.execv` 行 `# noqa: S606`，附固定解释器、
无 shell/凭证和 Q-027 理由；没有其它新增 noqa 或规则配置修改。Q-027 待本卡实际
合入并释放后，由协调者另派中央单写者登记，本作者没有中央写权。

## 服务行为与所有权

CLI 公开形状严格五参数：manifest，加 keyword-only 裁判 token 文件/env 二选一、
port 覆盖和显式 `--start-games`。纯 CLI helper 只导 stdlib/typer，通过 distribution
元数据检查 fastapi/uvicorn/mcp，缺任一固定退出 2；不加载 .env 或读取模型 key。
`execv` 就地替换 PID，只传清单/文件路径、环境变量名、端口和开关，token 不进 argv、
URL 或日志。服务 opt-in 模块才静态导可选依赖，server 根不 eager 导入 MCP。

冻结清单拒未知字段、JSON/YAML 重复键、非有限数字、非 strictint 端口和非 loopback
host。全部相对路径以 manifest.parent 为基点。监听前校验已有当前 schema SQLite、
dist/index/assets、音频/覆盖目录和真实非空 WAV，不建缺库、不迁移、不 mkdir。
赛道 ID 唯一，三席完整唯一；默认三席或逐局覆盖必须覆盖已有局，显式声明局须存在。
TTS 仅公开 WavImportProvider 的精确 text/voice 映射或显式 MacOSSayProvider。

`create_serve_app(manifest, referee_token, *, dependencies=None)` 使用同文件 frozen
ServeDependencies。工厂先校验输入，资源在同 loop 的异步 start/ASGI startup 取得，
使中途失败可以 await 确定性收尾。一个 BoundDatabase、持 runner_lease 的 registry、
controller、ShowTimelineSource/MediaRegistry、PlayerAccess、MCP manager 和 app hub
贯通；on_hub 绑定 app 真正产生的唯一 hub。连接与 registry.session 原样复用，UTC
显式注入，裁判 token 在玩家 denied_tokens 中。T18 inputSchema 由公开
export_mcp_tools 按 name 索引，不复制 Schema。默认只消费已有哈希凭证，不发行 token。

不 eager 遍历 registry.game；历史终局、预启动 SUSPENDED 和未附着 PLAYING 的裁判
只读详情可输出诚实 budget:null。公开 active_budget 只查已附着开放账户，未知余额
显式启用 allow_unknown_budget；旧 build_referee_view 默认仍抛 ObservationError。
已附着活动局返回真实预算。默认不开首回合、不 launch 模型；仅显式开关开始清单指定
DEALT 局。历史无主暂停/中段局控制和玩家写入继续 fail-closed。

GameRuntime 的实例累计暂停偏移只投影 game_clock_ms。原始 TurnRuntime、ProviderClock、
TurnBudget 和 deadline 始终使用 raw 时钟；草稿 raw 按 seq 记录，提交后同步结算并
清理，回滚重试覆盖同槽。恢复事实与暂停事实比赛时钟相同；多次暂停后新 ActionPlayed
精确扣除累计暂停，各局隔离，不依赖异步 after_commit，也不改写旧坏库。

静态路由仅 `/`、`/director`、`/stage` 返回 fd 验证的 index，text/html、no-store；
assets 逐级 dirfd/O_NOFOLLOW，末级 O_NONBLOCK、常规单链接，拒隐藏/遍历/链接/硬链/
非常规 inode 和白名单外扩展。未知 API 与页面保留真实 404，不做 SPA 吞错。
Uvicorn 单 worker、无 reload，proxy_headers=False、forwarded_allow_ips 空；原 HTTP/
MCP Host/Origin、WS 双子协议和舞台只读边界保持。

关闭门实例外层计全部 HTTP/MCP，lifespan 透传，WS 不计成永久在途写者。公开
handle_exit 瞬间封门，shutdown 在框架自身等待前有界等自然排干；新 HTTP 固定503，
新 WS 拒握手。超时/取消仍有外部请求时不关 DB/lease。真实归零后才 MCP lifespan →
controller 停托管 Task → B1 有限通知 → DB close → lease release。MCP enter/exit 在
同一个强引用 owner Task，取消关闭者不丢归属；重复/并发关闭可重试，关闭后的启动
拒绝，外部 Provider 永远不由本卡 close。

## 本轮亲跑与真实证据

所有新环境、缓存、输入、SQLite、Chrome profile 和命令仅写
`/tmp/phase2-c-serve-ctx_edcb615bd7b7/`（下称 E）。使用 CPython **3.13.7**、冻结
uv.lock、all-extras 独立 venv；另有冻结 base-only venv。E/commands 每条 JSON 记录
真实 argv 数组、cwd、开始 HEAD、exit、单调 wall 与 stdout/stderr SHA256；同名输出
完整保留。早期只读发现和 apply_patch 的原始操作另见本派工聊天工具记录。

工作树阶段本卡 **123 passed**。最终含本报告 tip 再执行相关 CLI、engine/tournament/
server/agents/stats、rules/layering、ruff format/check、mypy、diff 与范围保护，默认
全仓只在最终 tip 执行一次。真实结果以 E/final-receipt.json 为准；这里不把工作树结果
或旧 B1/B2 SHA 的测试数量写成新 tip 的成功。默认 65 个 live/slow/perf 排除和既有
google-genai MediaModality warning 按实际输出归属；未重跑旧 Python3.12 兼容失败。

| 验收               | 本轮入口和事实                                                                                                                                                                                                            |
| ------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 严格配置/静态负例  | test_serve_config/static：重复/未知/非法/非有限、缺库零创建、旧未来 schema 字节不变、缺资源、链接/硬链/FIFO/隐藏/遍历/扩展和未知 API                                                                                      |
| 唯一装配/凭证/预算 | test_serve_assembly/unknown_budget：同 connection/session、T18 Schema、真实 TCP HTTP+官方 MCP 同一账户，历史详情200/null且 owned connection 零 SQL；默认旧 guard 仍拒绝                                                   |
| 演出时钟           | test_serve_pause_clock/clock_edges：原失败断言、两次累计暂停、两局、真实预算/raw deadline、只读 context_account、幂等、SQL回滚含下回合草稿、RetryRunner 平台重试                                                          |
| 实际 CLI PID       | test_serve_process：文件/env 均由安装的 pkddz 入口 exec；只给实际 PID SIGTERM，不杀进程组；在途 HTTP/MCP 先封门503，正常/超时均有原始顺序与 SQL/Task 身份                                                                 |
| 显式释放与失败留权 | 只观察的 Python profiler 在同服务 PID 仍存活时见证 SQLite close，再由独立进程取得 lease；超时见证 SQL仍可读/lease blocked；不把 OS 退出自动释放当成功                                                                     |
| 托管驱动与不合作   | test_serve_driver_shutdown/process：公开 DTO 注入真实 BaseAgent，外部覆盖写请求先排干再取消驱动；真实 SIGTERM 的不合作失败存活门证明活 Task/SQL/lease 保留，父测试释放自然 done 后重试 close，非零退出；Provider 不 close |
| startup/取消/重复  | 实际占用端口失败仍显式 close/release；非法 factory、lifespan startup 取消、关闭者取消/并发/重复/超时自然放行均保留正确所有权                                                                                              |
| 基础安装           | base-only 真正冷导入无 server/fastapi/uvicorn/mcp/SDK；help/version/dealset、原 bot run 完成12局和 stats 成功；serve 缺 extras 固定 exit2                                                                                 |

真实浏览器 E/browser-final 使用安装的 CLI、已有合成 SQLite、公开 WavImportProvider、
本地 PCM，以及 E/source/web 的真实 npm build 产物。该副本的 **117 个 tracked web
文件**逐字节等于 c418 与本最终源码，没有覆盖原 web/dist 或触碰别人的服务。
headless Chrome 来自实际合法应用路径，独立 profile、1920×1080，无前台操作。
CDP 在 popup 脚本执行前启用网络观察；实际 DirectorPage 的 window.open 与同源
postMessage 引导真实 StagePage，完成鉴权、播放暂停、seek、倍率、镜头、字幕、正式
裁判暂停/恢复、同 rev 新事实、base1→rev2→base2→rev3 完整替换与过期409。
新 WAV/env 随编译立即200可读，SQLite events 发布前后全等，真实覆盖文件只含第三代
完整编辑；stage 上行帧0、HMR请求0。browser-facts.json、各代真实 timeline/媒体与
两张 PNG 保留，作者已实际查看两页截图，牌面/控制可用；不宣称原生音频解锁/FPS/OBS。

冻结 web 副本本轮 Vitest **24文件309 passed**，typecheck/build 成功；最终 tip 再执行
只读 gen --check、typecheck/build 和相关 web 测试，并逐字节保护三生成物：types.ts
`6171639d9a2cc140d22a89acd9b3a36fa1051d21aaf04eacae5456f30bb3ee95`，
contract-samples.ts `53a7ab0bf7230f3096f9f2a872490ec97d5aa8c2d671bcddf437d2251012c45c`，
contracts.schema.json `bca399751e3ab929a661702769322def8b3cafbd7de658e88abbc262c738d7ae`。
报告仅用同冻结锁内 Prettier **3.10.1**，无 web/锁修改。

## 失败、修正与旧资源保护

旧 lint-first/current-lint-all 的 S606、原100过2败的未知预算详情503、首次补修的工具
封套 oracle、pause-clock-original 和 browser-second/browser-diagnose 全部留存。
前两处产品冲突均先 ask 后按补裁定修复；暂停/恢复原断言及真实控制步骤未删除或
改成接受503，坏库/旧事件没有改写。首轮 fixture 引用了不存在的 hash_token，修为
真实 SHA256；YAML/mypy/格式/测试嵌套循环等初期失败也按真实日志保留。

浏览器首轮 popup 导航观察过早，另修事件等待；第三轮全部产品断言和截图已完成，
仅 CDP Browser.close 的预期 EOF 被工具当成异常，最终独立副本只修该收尾并在 popup
脚本前捕获网络。真实 SQL 的 ToolCalled 也占 seq，因此编辑目标/末尾 seq 从公开
真实结果取值，未修改产品事件或放宽断言。原脚本、修正副本、diff 和 hash 在 E 的
browser-input-proof/browser-final-input-sha256 文件；历史第二轮脚本仅由一次 helper
参数重命名机械反向复原，这一来源限制明列，不伪称有当时未建立的独立封存 hash。

注入模型在途时的 get_rules 会受原 TurnBudget 串行计时区间守卫拒绝503；首轮驱动
进程探针错误期待并发查询200，原失败与输入已保留。修正探针使用正式完整覆盖 PUT
作为外部真实写者，继续要求200和排干顺序，未改冻结预算。失败清理改为始终
自然释放测试门并实时落 stdout/stderr；第一次不合作探针在断言失败后等门超时，其
原始外层失败仍保留，不伪称该轮已完成全部子进程收尾证据。

首次含报告 tip `03c1c3a791b0ab75f8fd9149e17b44775b7971f0` 的定向套件为
3193通过、1失败、4排除、1既有warning；唯一失败是旧 CLI 测试还期待 serve 的
`T-22/T-24` TODO 提示。按本卡“对应 CLI 测试必要支撑”范围，仅把
`tests/tournament/test_dealset.py` 的 serve 参数行提示预期改为必需 `manifest`，
退出码2、消息断言及所有其它 AST 原样保留，未改 tournament 业务。
原输入副本和首次失败完整留存；范围脚本专门证明只有该常量一处迁移。
该轮在定向失败后即停止，尚未运行默认全仓；新正常提交后的完整门槛另以最终回执为准。

初始旧资源保护为46个明确根、751450项，规范清单 SHA256
`05301cb8bc07c8ab697603073dcfe223e5792debb0e82b0b34ad74ec55583443`。
只读普通文件内容、lstat 元数据/链接目标，不跟 symlink、不读 FIFO，不遍历家目录/云。
协调者 msg_d32d579be3d2 告知主人另授清理已删除42个完成工作区/分支；旧证据清单中
本清单实际仅 `/tmp/t30-t31-product-integration-00a8e04` 下已登记 source 工作树
及必要父目录元数据受影响，共9430项；其余45根及该根其它内容未变。初次保护
核对因此真实失败；旧清单/原 hash 不删除，不恢复或追删旧分支，完整缺失路径和父目录
元数据另列 protection-final-v2，不冒称全部旧树零变化。所有其它仍存旧日志/来源按
原清单逐项核对；若有未获解释的现存内容变化则由回执明确列为未通过。

本轮仅收尾自己的页、端口与短命进程，保留所有新证据。源码五新叶行数为
51/369/306/180/114，registry339，生产均严格<400、函数≤40，无压行或新增生产私叶。

## 复跑与交接

E/reproduce.py 接受全新输出目录与已有精确 tip checkout，拒绝覆盖，机械映射 runner
工作区路径并保存 diff/hash；建立冻结3.13.7环境、独立 npm 副本，执行定向/默认、
web、真实页面/CLI和静态门槛。历史旧资源清单属于本轮来源保护，不要求在被清理工作区
上凭空恢复。最终回执列出真实 argv/cwd/HEAD/exit/wall、完整父链、批准 mode/blob、
range-diff、clean、来源和117个 web 文件/三生成物字节证明；本报告不以未来计划代替
已测事实，也不自宣独立关闭、Gemini终审、M4/M5/AC12或后续事项完成。

## 独立复核、架构终审与唯一合入租约

原作者交付的最终代码为 `4f6b7334fbdef8177a05e72ea7eb5b4c11ba8678`。
独立复核 `/tmp/phase2-c-independent-4f6b733/review.md` 已通过且无合入阻塞：
其亲跑定向 3194 passed / 4 deselected / 1 既有 warning，真实 production 双页、
官方 MCP 与 HTTP 在途 SIGTERM、装配 owner Task、base-only 冷导入及终局 demo
均按该报告的实测归属保留。独立官方 MCP 探针初版重定向和 v2 封门后 list_tools
两次 harness 失败仍留存；v3 通过不抹去旧失败。作者默认一次 4874 passed /
65 deselected / 1 既有 warning 仅归原精确 tip，本合入轮不重跑无关全仓或六场景 GUI。

Gemini 响应 `msg_21dec6eb4e5b`（请求 `msg_760cd66d5304`）对精确 `4f6b733`
整卡只读源码终审零阻塞通过，批准 C 绝对 P0 第一顺位串行合入；架构师未亲跑测试。
完整裁定位于 `/Users/lefthand/.orca/bots/bot/gemini-phase2-c-final-ruling.md`。
协调者随后以任务 `task_85df632fe985` / dispatch `ctx_2a29c5e47de0` 独家授予
本轮 main、此报告与 PROGRESS 唯一 C 事实行写权；初始作者为上述精确 tip、main 为
`c4189785f93ade2019227731ea66dfbca347979d`，双侧 clean，正常 rebase 为 up-to-date。

本轮严格冻结 26 代码/测试 mode/blob，只追加本节与 PROGRESS 末尾唯一 C 行，最终
范围 28 路径。原 519 保护对象中仅 PROGRESS 获准追加，其余 518、117 个 web 文件
与三生成物保持原字节；原报告和进度完整前缀及全部历史失败不改。独立 3194/双页/
SIGTERM/base-only 与作者 4874 的证据按等价 blob 复用，**不是本合入轮重跑**。
原 9430 项外部清理及旧来源限制仍沿用上文事实，不重新遍历几十万旧资源或改写原证据。

本轮独占证据目录为 `/tmp/phase2-c-approved-main-ctx_2a29c5e47de0/`。
分支及精确 ff-only 合后实际 main 各一次展开排序路径的最小 pytest、format/ruff/mypy、
锁内 Prettier 3.10.1 报告检查、diff、只读 gen 与保护/clean，以及 main 一次含
typecheck 的 build 和绑定 main/src、main/web/dist 的实际已安装 CLI 终局短烟验，
其真实 argv/cwd/HEAD/exit/单调耗时、merge stdout、最终 SHA/tree、lease 见证及明确
释放唯一写权，以该目录 `receipt.md` / `receipt.json` 的最终实测为准；本追加不在合前
预写未来成功，不通过循环事实提交自引用 SHA。原 main dist 另保存在该目录供来源审计。

新的可复用 demo、0600 合成 token 文件和启动/停止脚本只在该独占目录创建，服务短烟验
后停止，由协调者核回执后启动持续演示。范围仅离线合成已终局 2D 可操作基础版，
零真实凭证/供应商/云/付费；不宣称自动真实模型对局、T-32 3D、OBS、AC-12、M4/M5。
本租约不包含 Q-027 登记或其它卡，后续中央单写者仍须协调者另授，不 push/PR/helper。
