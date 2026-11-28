# 阶段 2A：ShowTimelineSource、MediaRegistry 与本机包络服务

事项44作者交付；仅实现 Gemini `msg_cbd3ab36d3c8`（答 `msg_d3a05e65e381`）批准的首卡 A。
起始 main/分支均为 clean 的 `1f67c2eb443e26365e88088b71abe03ddcd650ed`，起始 tree
`7849771acc4f321621ad82a4302e735dce053df2`。分支为 `guoxiang/show-media-source`，
生产代码及测试正常提交 `d216b684a84499bd7b65b67282db02b016129fc7`；随后仅正常追加本报告。
`git rebase 1f67c2eb443e26365e88088b71abe03ddcd650ed` 返回 up-to-date，代码 SHA 未变。
没有 amend/reset/压历史、main 写入、push、PR、helper 或清理操作。

含完整报告的最终精确 tip、tree、父链、clean、每条最终检查结果及实测 wall 由仓外
`/tmp/phase2-a-show-media-1f67/receipt.md` 和 `final-provenance.json` 收口。
所有最终门槛在该同一 clean tip 亲跑，避免在报告内自引用未知的提交 SHA；失败记录保留，
若有修复只追加正常提交并重新执行受影响门槛。

## 实现与精确文件边界

新增生产文件仅 `src/pkddz/server/media_registry.py`、`show_source.py`；最小修改仅
同目录 `__init__.py`、`referee_models.py`、`referee_api.py`、`app.py`。
新增测试仅 `tests/server/show_media_support.py`、`test_media_registry.py`、
`test_media_routes.py`、`test_show_source.py`、`test_show_media_integration.py`；
加本报告共 12 个文件。`referee_files.py` 和 `referee_timeline.py` 完全不改，
Q-021 锁、compare/render/replace、回滚、隔离与原子文件发布保持原实现。

`ShowTimelineSource` 显式接收数据库 Path、可信 seats 回调、TTSProvider、可选 registry；
不读环境/模型配置/凭据，不构造 TTS 客户端，不启动系统 say 或付费供应商。
每次验证 ID/已有数据库后，以 SQLite 公开 URI `mode=ro` 打开，消除 exists→connect
之间被移除时创建空库的竞态；立即 `query_only=ON`，`BEGIN` 一个只读快照，公开
`read_game`/`read_events(from_seq=0)` 读取全事件后关闭连接，再公开 TypeAdapter/fold。
不按 games 终态缓存筛选事件。缺库503且不创建/迁移、缺局404；Store/Fold/Validation、
Timeline/TTSError 等使用固定安全503；取消原样传播。

基础调用公开 `compile_timeline` 得 rev1；server Overrides 严格经
`ShowOverrides.model_validate_json(document.model_dump_json())` 转换，公开
`apply_overrides(..., expected_base_rev=document.base_rev)` 从原事实完整重编译。
每次 read 的 `_CollectingTTSProvider` 只收本次 SpeechAudio，合成期间不登记，合法
Timeline JSON 序列化成功后才整批登记。没有叠加已覆盖 Timeline 或私改顶层 rev。

`MediaRegistry` 只接受可信 SpeechAudio 能力；64位小写hex种子非法即 ValueError，
实例目录、不可变集合快照和 threading.Lock 均独立。缓存键保持文本/配置 sha256，
没有错误要求 WAV 内容 sha256 等于键。批量验证命名、正整数时长、内存有限数值包络，
再绑定 O_DIRECTORY/O_NOFOLLOW 目录 fd；两个父目录 lstat 的 dev/ino 必须匹配 fd，
文件相对 dir_fd 以 O_RDONLY/O_NOFOLLOW/O_NONBLOCK 打开，必须 regular 且 nlink=1。
标准库 wave 读取非空且完整帧，磁盘 JSON 必须非空有限数值数组，拒 bool/NaN/Inf。
全部成功后持实例锁一次合并；任一失败/取消零新增，也不撤销其他调用已有白名单。

注册器作为独立叶模块不依赖 HTTP 错误模型或 referee_files，形成普通模块 DAG；
登记验证在叶模块内有窄的 dirfd 读取，HTTP 媒体服务直接复用既有
`referee_files.directory/_read/_HASH/read_audio`。未借函数内 import、动态加载或检查器豁免
规避循环；规则/分层检查实际通过。

LocalResources 新字段放在既有 uncertain_games 后，保留全部旧位置参数和 audio_hashes。
未提供 registry 时每个 RefereeApi 创建独立实例；显式提供时校验 audio_dir 精确等于 audio，
非空 audio_hashes 必须为 registry 子集。动态编译与 HTTP 共享媒体能力须由可信装配方
显式传入同一个 registry；可选 registry 的独立 source 不隐式寻找 app。

WAV 与新增 `.env.json` 路由共用实例白名单，按原 T24 local_peer 判据匿名开放，
不赋裁判权限、不加 CORS、不改 Origin/认证。非本机403；无效键、未登记、缺失、
符号链接、硬链接、非regular404；已登记但损坏的包络503固定 `Resource unavailable`。
WAV/包络分别 `audio/wav`/`application/json`。旧 T24 种子 WAV 不被强制重新登记为新格式。

## 真实业务链与安全实证

本轮不是静态成功 Timeline 桩：测试装配把真实 SQLite 事件接到新生产 source、公开
show 编译/覆盖、真实 create_app 与实际文件 IO。确定性本地 provider 按文本/配置哈希
生成 8kHz、16bit、单声道、640帧/80ms PCM WAV，以及4个有限包络样本；
它仅用于作者测试装配，不是新增生产 TTS 供应商或真实付费/系统 TTS 验收。

`test_show_media_integration.py` 在 app 启动后、空目录/空白名单首次 GET 编译，
WAV/包络立即200；PUT set_taunt 后，在任何新的 timeline GET 之前就验证新键两媒体200，
无需重启。随后真实 base1→rev2→base2→rev3，第二代留空完整覆盖移除旧台词/marker，
clips 回到基础内容；过期base1为409且覆盖文件字节不变。
每次覆盖前后原 events 全部列（含 payload_json/ts，用 text_factory=bytes）逐字节相等；
另行追加合法 TurnSuspended 后同rev3 GET水位从4到5并显示SUSPENDED，原行前缀不变，
追加行单列核验，未把允许追加误判为全部事件hash必须不变。

仓外 `probe.py` 另通过本轮自己创建的127.0.0.1临时端口、真实 uvicorn/TCP HTTP重复上述
业务链，并保存每个HTTP状态、内容类型、字节数/sha256、事件前后摘要与追加行。
代码提交上的 `code-tcp-probe` exit0、0.722s，11个实际请求；最终tip再亲跑一次，
结果位于 `tcp-final/proof.json`。脚本有文件/HTTP业务断言，非只以工具exit0判成功；
完成后只关闭自己的HTTP连接、socket、服务线程，并断言线程已停。

安全矩阵覆盖同目录未登记真实文件、路径遍历/非64hex、外目录和目录别名/根symlink、
WAV/包络symlink、nlink>1硬链接、目录/FIFO/缺失、损坏/空/截断WAV与损坏包络、
非loopback与无peer。localhost/testclient仍按既有T24规则处理，没有放松规则。
批量后项失败/注入取消保留既有种子且不留下前项；真实编译后第二媒体坏包络时零登记；
后项TTSError/CancelledError与错误覆盖目标不发布假覆盖。
真实 create_task.cancel 在合成await挂起处传播，另一并行read仍成功且能力不被回滚。
默认两个app registry隔离，显式共享registry的两个app按预期共享；旧位置参数/旧种子兼容。

只读实证在实际 read_events 内确认单事务与 query_only=1，尝试 UPDATE games 被SQLite
引擎拒绝（不靠events append-only触发器）；TTS回调确认该连接已关闭。
另在 read_game/read_events 之间用独立真实连接提交新事实，本次快照仍读旧前缀，
下一read才能见新事实；缺库、检查后删除竞态、缺局、空坏schema、坏JSON/事件/fold均覆盖。

本卡能力边界是可信装配和可信 TTS 返回对象的媒体读取授权；不声称防止恶意可信provider
任意修改宿主状态，也不承诺媒体登记与Q-021覆盖文件发布是跨资源原子事务。
既有 app 的其它裁判存储预检仍沿用既有实现；本卡只对新source的快照提供引擎只读保证。

## 本轮实跑、失败保留与最终门槛

记录器 `evidence.py` 保存每条 argv数组/cwd/exit/单调时钟wall、前后精确HEAD/tree/status、
tracked diff摘要、日志sha256；后期另加全部工作源文件内容聚合摘要。
早期dirty WIP的HEAD只是实际基点，不冒充基点未修改源码可通过；
`initial-wip/`、`second-wip/`保留对应原文，完整失败日志不覆盖。

| 已完成检查                                       | 本轮结果（wall为wrapper实测）              |
| ------------------------------------------------ | ------------------------------------------ |
| 原锁 uv sync --locked --extra server --extra llm | exit0 / 1.958s，独立env                    |
| 原锁 npm ci（新缓存）                            | exit0 / 3.322s，不改依赖/锁                |
| pre-targeted：server + show + 规则/分层          | 555 passed / exit0 / 10.601s               |
| pre-ruff：uv run ruff check                      | exit0 / 0.042s                             |
| pre-mypy：uv run mypy src                        | 127源码文件 / exit0 / 1.125s               |
| wip-protection：非白名单及根身份                 | 487保护文件、232既有根/SDK导出身份 / exit0 |
| code-tcp-probe：真实TCP G3链                     | 11业务请求 / exit0 / 0.722s                |

保留的原失败：first-ruff为导入顺序、未使用导入、返回类型/行宽；
ruff-fix-initial为测试语句数，提取具名核验函数解决；integration-first为测试误用
GameState.seat_map，改为公开state.created.payload.seat_map；focused-second为91过2败，
仅两条把既有localhost当非loopback的错误测试假设，改为复用原判据并增加localhost通过矩阵；
wip-ruff为测试导入顺序，wip-mypy为实例字段Optional未收窄，改用局部变量收窄后赋字段；
fix-imports保留格式化前新增取消测试行宽失败。未改规则、分层、配置或加豁免洗绿。

最终同一含报告clean tip亲跑以下门槛，全部 argv/cwd/exit/wall 与输出见
`commands.jsonl` 的 `final-*`、`validation-summary.json` 和 `receipt.md`：

- `uv run pytest tests/server tests/show tests/test_code_rules.py tests/test_layering.py`，
  包含原Q-021全组，专项98项（无需live/slow/perf）。
- `uv run ruff format --check`、`uv run ruff check`、`uv run mypy src`、
  `git diff --check 1f67c2eb443e26365e88088b71abe03ddcd650ed HEAD`。
- 合理默认 `uv run pytest` 仅一次，原项目默认排除live/slow/perf；不会重复无关全仓。
- `npm run gen:types -- --check` 三产物只读检查，仅一次必要影响核验；本报告锁内Prettier检查。
- `probe.py` 真实TCP G3链、保护/根身份、旧材料末次封存逐字节相等。

## 保护、复用来源与复跑

变更前先封存原事项40 `/tmp/t30-t31-product-integration-00a8e04/` 全树，
不跟symlink，逐项mode/size/sha256或link目标。23,211条的本轮格式manifest
`old-before.json` SHA256为 `5e63cbff8b6eaa739cadc139b816c98dc601200ac030b05b958731ad4930f3cd`；
结束生成 `old-after.json` 并逐字节比较。没有递归复制旧大档案，没有执行其旧脚本，
没有写旧env/cache/pyc、旧报告或旧失败。不同历史manifest格式的hash不混作同一文件。

裁定文件sha256为 `055d01941ab20a1cea65b4b219b188aa0bb962e3249ce882748face5517ac5a9`；
原事项40报告为 `6b5ff564e5b9fbdac37323d4c5aebc42f18a2237699e4717bc2ad49d303ca454`；
其 `edited-media-proof.json` 原新台词WAV/包络均404且磁盘存在，作为未被改写的原G3来源，
本轮新链另列，不覆盖旧反例。事项41已合报告仅作为公开多代覆盖/Q-025事实来源，
不把其历史测试计入本轮；本卡无复用测试绿项。所有输入hash在 `inputs.json`。

`source-before.json`/`base-tree.txt`与最终provenance逐项比对全部487个非白名单tracked
文件的工作字节/原blob，涵盖禁改生产包、web、中央文档、测试规则、依赖和锁。
server根原13对象身份保留且仅增两个授权对象为15；全部普通根与SDK根共232个
既有导出逐对象 `is` 比对其原声明模块来源。生成三文件及冻结wire同样受保护。
最终源文件、脚本、日志及证明索引由 `artifact-hashes.json` 给出。

可在已有clean checkout运行（新证据目录必须不存在）：

```sh
python3 /tmp/phase2-a-show-media-1f67/rerun.py /tmp/phase2-a-show-media-replay-UNIQUE /absolute/path/to/checkout
```

复跑脚本核对生产/测试与代码SHA一致，按原锁建立独立环境/缓存，运行专项及既有回归、
静态、一次默认pytest、只读生成与真实TCP链，保留原始输出；不创建worktree或提交/合并。
全程 `PYTHONDONTWRITEBYTECODE=1`，UV/XDG/ruff/mypy/hypothesis/npm缓存使用本轮新目录。
没有GUI、探锁/唤醒、OBS、真实推理或收费调用；安装SDK不表示调用模型。

本次为作者自测交付，不独立关闭问题。之后仍需新独立复核者核原反例与真实链、Gemini终审，
并另授唯一main租约；中央另一写者仅在A独立通过后补05§4.2的env路由行。
不写05/QUESTIONS/06/PROGRESS，不自行派中央任务，不自动接未授权B/C的运行时所有权、
Control/postcommit或serve/静态托管，不宣称M4/M5/AC12/OBS/3D/真实付费完成。
