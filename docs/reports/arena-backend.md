# 事项 60：Arena + DeepSeek 后端离线实现

状态：后端实现、精确门面契约同步及最终离线门禁均完成，交独立审与架构终审。最终定向全集 2891 passed；没有 push、PR、main 合入或真实 API 请求。

## 基线与授权

- 工作树：`/Users/lefthand/orca/workspaces/pkddz/arena-deepseek-backend`
- 分支：`guoxiang/arena-deepseek-backend`
- 基线：`ffab94a4a8523c9462ea6286d18d8fe573cf9761`
- 依据：仓库 `docs/06-coding-standards.md`、实际 SDK/Guard/Session/BaseAgent/CallAudit、RuntimeController/Registry、serve 生命周期、公开 DealSet/store/engine 建局入口。
- 架构冻结：协调者提供的 `arena-wire-proposal.md`、`gemini-arena-precise-supplement.md`、`gemini-arena-live-semantics.md`、`gemini-arena-symbol-corrections.md`。
- SDK 七项出口依据架构 `msg_4580f9b4a81c`；两处既有测试契约的精确扩展由协调者答复 `msg_40c0f2c28e80` 批准（请求 `msg_509697e0de61`），不增加生产/main/真实 API 权限。
- 仅本人实现，无 helper；未触碰主仓库真实 `.env`、聊天密钥、用户演示服务或 22916/8427/T31。

## 实现闭包

`agents/deepseek_agent.py` 固定 `https://api.deepseek.com/v1/chat/completions`，复用原 SDKHTTP、最终发送门、SDKSession、五工具 schema 与安全捕获。官方 OpenAI 客户端 `max_retries=0`，只发 `max_tokens`、`thinking: {type: disabled}`，不发 OpenAI reasoning 参数；保留原 `strict: false`，不修改 schema，不盲重试 400。原始 DeepSeek cache-hit/cache-miss/total 计数严格校验，坏响应、凭证回显或未知计费字段不能执行工具。

`agents/sdk.py` 按补裁定仅扩充 `SDKHTTP` 与 `create_deepseek_provider`。普通 `agents/__init__.py` 未改。默认 serve 不创建 SDK、不读模型环境；Arena 的可选 SDK 只在明确启用后导入。

五个 `server/arena_*` 叶分别负责可信配置、持久化账本、窄 Provider 组装、唯一运行时会话与安全 HTTP 路由。服务仅有原 BoundDatabase、Registry、RuntimeController、BaseAgent 与同席窄桥；BotProvider 只接收玩家 Observation，模型请求不含他家手牌、全知 state 或原始裁判事件。

Arena 按公开 `create_dealset` 与 store/engine 接口原子保存 GameCreated、Dealt、GameRecord/缓存，原 controller 驱动完整真实事实与 CallAudit。一次一局，可顺序创建多局；Bot 身份明确标为 Bot，真实模型不失败回落到 Bot。pause/resume 复用公开 suspend/resume；stop 保留真实 TurnSuspended 前缀，绝不写 GameForfeited 或伪造胜负。

`/api/arena/*` 默认不存在。显式开启后，所有读写均要求 loopback peer 与可信 loopback Host/端口；POST 另要求 JSON、自定义头与同源 Origin/Fetch-Site。错误固定脱敏，不回显请求 input 或 SDK 异常。密钥文件只读指定变量，拒绝 symlink、hardlink、重复键及非私密权限；文件缺失不回退 ambient。符合既有 SDKConfig 凭据契约，显式选择的文件变量只发布至指定进程环境变量。

live 使用原固定 RefereeView 与 ShowTimelineSource 编译 Timeline；seq 等于最后已提交事实 seq。同 seq 的 calls/cost/status/error 可更新，时间轴按事实 seq/覆盖文档缓存，台词/音色另缓存本地 TTS，避免每次轮询重复合成。任意模型自由台词默认走本机 macos_say，或明确注入本地合法占位 TTS；不改变旧 wav_import 的严格映射。新媒体通过原 MediaRegistry 验证登记。

停机保持封外部门、排干在途请求、退出 MCP、关闭原 controller/数据库、最后关闭 Arena 自有 SDKHTTP/账本锁；控制器隔离失败时不提前释放所有权，重试可以完成关闭。

## 费用保证

- 默认模型 `deepseek-flash`、1,000,000 context、max_tokens 2048、最高输入 $0.30/M、最高输出 $1.20/M，均来自协调者提供的本次官方核验与架构冻结；自定义型号必须显式声明上下界费率，不沿用另一型号默认费率。
- 发送前每次预留 `context_tokens * input_price / 1M + max_tokens * output_price / 1M`，默认精确 `$0.3024576`。
- 三席、跨回合、显式尝试共享单局 `$0.50`；所有局共享全测试 `$2.00`。客户端只能降低单局 cap。
- 独立常规单链接账本文件，稳定 sidecar 生命周期独占锁，同目录原子替换与 fsync；不增 SQLite 表、不改 schema。
- 完整合法 usage 按最高费率结算并释放差额。未知 usage、401/402/429/5xx、取消、超时或不确定请求保留最坏预留，持久化全局阻断后续付费；重启不清零。成本未知明确返回 null，不用零标量冒充完整。
- SDKSession 的每席后置费用限制仍只是软阈值；硬控费声明仅来自此发送前共享账本。默认 Arena 有限重试为一次，不自动重新发费。

## 验证与原始证据

环境准备：`uv run --offline --all-extras python -c 'import sys, openai, httpx2; print(sys.executable); print(openai.__version__)'`，退出 0，2.053 秒，离线缓存建立本工作树 `.venv`，官方客户端 3.60.0；无依赖锁改动。

完整 argv 的解释器前缀为 `/Users/lefthand/orca/workspaces/pkddz/arena-deepseek-backend/.venv/bin/python`，下列使用该绝对路径的 `python -m ...`。证据目录 `/tmp/arena-backend-evidence`；执行器 `/tmp/arena_backend_validate.py` 记录 argv、cwd、退出码、墙钟耗时、原始输出 SHA-256。测试环境仅传最小 PATH/PYTHONPATH、临时 HOME，未传真实密钥；pytest 默认排除 live/slow/perf。

| 执行 | 退出/结果 | 耗时 | 原始输出 SHA-256 |
|---|---|---|---|
| 基线 `python -m pytest tests/agents tests/server tests/tournament tests/test_code_rules.py tests/test_layering.py`，git archive 的独立临时树 | 0；2701 passed，3 deselected，1 原 warning | 96.522s | `46e972da9bb2bed3b9268e553f8c35201b1a1bd7e079f82a8ce0e4a68835e33c` |
| 首次当前全集同 argv | 1；2885 passed、4 failed，3 deselected，原 warning 保留 | 109.391s | `61be363aefb50fdb7f606129cc7a779854ef73555681d83455ac643441a8ba82` |
| `python -m ruff format --check` | 0 | 0.101s | `fa75082771a918592efff7dc2b2d1652453706129cd88f2a9d488988c2dd485b` |
| `python -m mypy src` | 0；147 source files | 1.554s | `6cc51e6d734f69afc4b639a3379d25d6b00f3cd05159e86430b9b95bc9fb1745` |
| 最终 `python -m pytest tests/agents tests/server tests/tournament tests/test_code_rules.py tests/test_layering.py` | 0；2891 passed，3 deselected，1 原 warning | 116.507s | `ad25093089098f18aa459cb84f8afcf7b663b5faf416d93edc79c2809af7c06d` |
| 最终 `python -m ruff format --check` | 0；442 files already formatted | 0.089s | `b3db1c634f1478a2b1e9bb3f0a27ddf30d605c15aa7d7aecb37fe7134caeb5b3` |
| 最终 `python -m ruff check` | 0；All checks passed | 0.049s | `82b3e6a6c090a57601d22943bd23fca9218d1031dbe5a7b754092f9a156b4f18` |
| 最终 `python -m mypy src` | 0；147 source files | 1.216s | `6cc51e6d734f69afc4b639a3379d25d6b00f3cd05159e86430b9b95bc9fb1745` |

首次当前全集的四个新失败，原始断言未修改，完整原始输出保存为 `targeted-before-facade.log`，元数据 `targeted-before-facade.json`：

1. `test_exact_facade_exports_and_leaf_identity`：原 PUBLIC 列表五项，已批准 SDK 门面为七项。
2. `test_provider_classes_and_internal_leaves_not_exposed`：原来禁止暴露 SDKHTTP，本次架构明确要求 opt-in 门面导出 SDKHTTP。
3. `test_facade_only_has_static_imports_and_export_list`：同一五项 PUBLIC 列表与新七项冲突。
4. `test_facade_cold_import_constructs_no_client_or_io`：子进程 `sdk_import_probe.py:76` 仍断言 `len(sdk.__all__) == 5`，尚未进入零客户端/零网络/零写入结果比对。

已按协调者精确授权同步测试闭包：`tests/agents/test_sdk_facade.py` 只同步七项 PUBLIC、两个新增叶身份与批准的 SDKHTTP 可见性，并增加 DeepSeekProvider 实现类仍隐藏的断言；`tests/agents/sdk_import_probe.py` 仅把导出数量断言从 5 改为 7。其他供应商类/内部叶不可见、无魔法导出、静态门面、普通 agents 冷导入、HTTP/网络/文件写入计数断言全部保留。

原断言版本原样保存为证据目录下 `original-test_sdk_facade.py`（SHA-256 `e2cd38376eba5a2483cad78e0327d3f3c0f7037615087d1545ba4401f55c38e9`）及 `original-sdk_import_probe.py`（`4b50e2805576cbdc08ebd20d94786ec4396b6137106549e2449895dd068533fb`），同时可从基线 Git blob 复核。原四红输入/完整输出和元数据没有被最终绿测覆盖；历史静态检查保留于 `checks-before-final.json` 及对应日志，最终证据为 `targeted.json`、`targeted-0.log`、`checks.json`、`checks-0.log`～`checks-2.log`。

新增定向测试已验证完整 SQLite Bot 局、双 fake DeepSeek 席位局、顺序建局、并发双 create、公开输入隔离、原 CallAudit、未知费用、共享跨席 cap、跨局总 cap/重启、持久化失败、文件锁/坏文件、CSRF、缺 key/禁用、真实 pause/resume/stop、同 seq 调用与费用更新、媒体登记读取、实际控制器隔离与关闭顺序；fake HTTP 全截获，无真实网络调用。

开发中的中间失败同样保留说明：初次 DeepSeek 测试 6 failed/121 passed（5.30s）为复用的 OpenAI observer 假响应缺 DeepSeek cache 计数，保留 observer 断言并注入正确 DeepSeek fixture 后通过；规则检查两次分别定位 `_create_facts` 与测试 `handle` 超过 40 行，抽取具名函数后通过；ruff 后续定位测试门缺显式结束路径，已补明确失败分支。新增生命周期/配置/rules/layering 定向执行 73 passed（5.34s），授权同步后的门面/DeepSeek/Arena/rules/layering 定向执行 238 passed（14.31s）；最终统一验证见上表，未屏蔽旧断言或失败。

## 范围与生成物保护

`/tmp/arena_backend_protect.py` 对基线执行排除精确白名单后的 `git diff --exit-code`，退出 0；`protection.json` 记录完整范围、每个变更 Python 文件行数与 SHA-256。交付仅 19 文件：10 个生产文件、8 个测试文件、本文报告；所有 Python 文件严格小于 400 行（最大 396），函数/参数/控制流/依赖规则由完整 rules/layering 门禁验证，零新豁免。

普通 agents 根、engine/store/tournament/show/tts、旧 server 其他文件、整个 web、依赖锁/规则/中央文档及冻结 schema 均与基线原字节一致。三份生成物逐字节比较基线并复核 SHA-256：

- `web/src/shared/types.ts`：`6171639d9a2cc140d22a89acd9b3a36fa1051d21aaf04eacae5456f30bb3ee95`
- `web/src/shared/contract-samples.ts`：`53a7ab0bf7230f3096f9f2a872490ec97d5aa8c2d671bcddf437d2251012c45c`
- `web/src/shared/contracts.schema.json`：`bca399751e3ab929a661702769322def8b3cafbd7de658e88abbc262c738d7ae`

未重跑无关前端或真实联网。真实模型生成请求数为 0，真实 API 费用为 0；所有模型输入/响应和密钥值均为专用合成测试数据。

## 边界与交接

真实 DeepSeek schema 接受性、模型能力及实际费用体验不在本 worker 权限；本报告不把 fake 或配置存在标成真实 API 已验证。`strict: false` 的原 schema 已离线逐值验证；服务端若拒绝请求会诚实暂停并保留预留，不放宽 schema/自动重发。真实模型与费用封顶下的一次集成验证由协调者另派。

本报告随本独立分支普通提交交付，精确 SHA 与 clean 状态由 worker_done 回执提供，避免在提交内伪造自引用 SHA。独立审、架构终审、协调者合入与一次真实封顶验证仍待后续授权执行；本 worker 没有 main 租约或合入权。

## a59137f 独立审七项修复（task_05197c2c2c64）

以上为 a59137f 的历史实现与证据，不代表其独立审已放行。本节记录原作者分支的追加修复；原独立审结论为 2 项 P1、5 项 P2，本轮不掩盖原 23 探针的 15 绿/8 红，也不改变原作者旧四红记录。

本轮依据协调者 `ctx_c21ccdbe1582` 修复授权；R1 两个复现器的验收修正由 `msg_6ddc3032c08f` 明确批准（问询 `msg_8ca9d50ceb3d`）。修复仍限定五个 Arena 生产叶及对应测试，不修改冻结 controller、SDK transport、engine/store、wire、前端、依赖锁或规则，不新增生产叶、公开出口或豁免。

### 机械复现与原件保护

先在 clean 的精确 `a59137fda067ac6a146d9facd28b52a9b5db3e92` 亲跑原 23 项探针，得到 **15 passed / 8 failed，exit 1**。执行前后 HEAD、tree `c017fb68324c06e2bc3223711ce47a922bed3147`、clean 状态一致；不是在错误的独立审旧源码上运行。原审完整报告及探针目录 `/tmp/arena-backend-independent-a59137f-52u4yklo` 始终只读。

本轮独占证据目录 E 为 `/tmp/arena-backend-fix-a59137f-wdl0y0gk`。`original-manifest.json`、`original-byte-verification.json` 逐字节核验复制的原报告、执行器、guard、四个探针文件、ledger_child 及旧日志/JSON共 16 项；原件和副本哈希全部未变。原作者旧四红、原断言版本与原 JSON 另完整保存于 `E/author-old-four-red/`，沿用前文原 SHA-256，未覆盖任何旧失败。没有重新声称亲跑原审的其它历史门禁。

`E/fix_run.py` 沿用原执行器的参数与隔离 guard，但 cwd/PYTHONPATH 明确绑定本作者工作树；每次先核实 `pkddz.server.arena_cost.__file__` 在本树 src 内。所有运行记录完整 argv、cwd、exit、墙钟秒数、执行前后 HEAD/tree/dirty 状态、tracked diff SHA-256、Arena 源码及新增测试文件 SHA-256。测试环境只继承明确白名单，HOME/TMPDIR/缓存均在 E；外网连接/DNS及 E 外 `.env` 访问由原 guard 拒绝。没有真实 API、费用、主仓 `.env` 或聊天秘密读取，没有操作持续演示 22916/8427/T31、main、push/PR/rebase 或 helper。

### 七项修复与证据

| 项 | 实现变化 | 验证结果 |
|---|---|---|
| R1 / P1 | 生命周期同时持 sidecar 和当前 ledger inode 的 flock，固定目录 FD；每次准入/保存前核对目录、锁、账本路径与已持 FD 的身份及账本内容元数据。自有原子 replace 在发布前锁定新 inode，接管新 FD 后才释放旧 FD。 | B 换 sidecar 后在账本 inode flock 处收到指定 `ArenaBudgetError: Arena ledger ownership unavailable`；A 检测锁身份变化收到 `Arena ledger identity unavailable`，两进程预留均为 0，原持久事实字节不变。另有正常原子 replace/进程接管阳性对照、常规 ledger 替换/父目录替换/原 inode 内容变化与未结预留保留测试。 |
| R2 / P1 | live 在编译入口同步取 state/seq/事实状态，TTS await 后仅刷新允许变化的调用/费用/错误元数据，不拼接新终局状态。 | 阻塞 TTS 后推进至 finished、pause、stop 三种结局：本轮保持一致旧前缀；下一次轮询取得真实最终 seq/state/Timeline/result。每次只编译一次，不用无界重编译等待游戏停止。原 TTS 终局反例原断言通过。 |
| R3 / P2 | create 的 201 前等待原 controller 已进入真实玩家回合的事件握手；等待者取消不取消受管驱动。 | ASGI 无额外 sleep 的立即 stop、pause→stop、pause→resume→stop 均成功，留下 TurnSuspended 而非伪造胜负，下一局可创建。若取消期间刚好换回合，仅在所观察回合已推进且真实 Task 已结束后，再经公开 suspend 完成整局暂停意图；原 controller 不改。 |
| R4 / P2 | 工厂入口与原 BaseAgent 公开 run_turn 的窄代理观察 `asyncio.current_task()`，更新同局真实 Task 归属及回调；resume 等待替换 Task 进入，忽略旧 Task 的迟到回调，已结束的非终局驱动不再显示 running。 | 原恢复工厂失败反例通过，session.task 确为替换 Task、固定脱敏 error 可见；缓存 agent 的恢复 run_turn 抛错也可见，显式 stop 后能新建下一局。不读取 controller 私有字典，也不新增引擎/供应商/审计实例。 |
| R5 / P2 | 金额解析的窄 try 同时捕获 Decimal InvalidOperation 与 ValueError。 | 坏语法、非有限、负值、零、越上限及错误类型均返回 422 application/json / `{detail: Invalid request}`；零建局、零预留、零假 HTTP。原纯文本 500 反例通过。 |
| R6 / P2 | 预留、累计、比较均使用 Fraction 与足够精度的有限 Decimal 转换，不依赖 ambient Decimal context。 | 原高精度费率反例通过；将 context.prec 降至 4 后连续 15 笔结算及持久化重启仍逐项等于独立 Fraction 判据，单局/总额等号边界允许，低于一次精确预留的上限拒绝。默认预留仍精确为 0.3024576。 |
| R7 / P2 | Arena provider owner 持有唯一真实清理 Task，通过 shield 等待；取消关闭调用者不取消已进入的 inner.aclose，后续关闭等待同一 Task，完成后才释放 ledger。 | 原 inner 关闭事件反例通过；新增取消/并发重试/重复关闭确保 inner 实际完成且仅调用一次，ledger 在完成前保持持有；borrowed inner 调用数为 0。原 controller 隔离、取消前关闭与邻界 13 项继续通过，不以 wrapper/client.closed 推断实际完成。 |

为保持 400/40/5，原 `_created`、`_dealt`、`_CachedTimeline` 在两个既有 Arena 叶之间机械搬移，内容逻辑不变；新增的 `_ObservedAgent` 只委托原 BaseAgent 的公开协议和同一个 audit/history。没有增加 root 包出口或更改原公开签名。

### R1 验收修正的精确归属

原 `test_probes.py:34` 与 `test_totalcap.py:31` 强制第二进程构造成功并输出 ready，随后还无条件要求旧 owner reserve 成功；正确的前置拒绝无法让这两条原复现器原样 exit 0。协调者已核对并更正该要求，生产 fail-closed 目标未放宽。

- **旧产品漏洞**：clean a59137f 原 23 探针 exit 1，15 通过/8 失败，原同局双预留 0.6049152 超过 0.50、原跨局总授权 2.2172032 超过 2.00。
- **修复后原复现器**：原文件/输入/断言/guard 不改，原样复跑 exit 1，21 通过/2 在 ready 断言处终止；明确标为“原攻击复现器在前置安全拒绝处终止”，不称原两项通过。B 已在构造时被账本 inode 锁拒绝，不能进入费用准入。
- **获批衍生安全断言**：`test_probes_derived.py`、`test_totalcap_derived.py` 与 `ledger_child_derived.py` 只增加这一明确拒绝分支；`r1-derivation.diff` 保存逐行机械差异，`r1-derivation-manifest.json` 保存原/衍生哈希。只捕获指定领域异常并核对原/替换锁 inode、常规单链接、子进程正常退出/无 stderr、无新预留且磁盘字节未改；崩溃、JSON 解析失败、通信超时或其它异常均不会被视为安全成功。两项均 exit 0。

衍生完整日志记录两进程各自是否准入及金额、原历史已花费、未结预留、持久 facts、实际共享总额和原假设双授权等式：同局 A=0/B=0；不同局 A=0/B=0，原历史 `1.612288` 原样保留，合计仍 `1.612288 <= 2.00`。失效 owner 再次 reserve 仍拒绝。仓内回归还有正常接管成功及未结预留保留的阳性/阴性对照，防止一律拒绝蒙混。

这些证据覆盖本次确定性的 sidecar/账本/目录替换及内容身份边界；没有穷举外部同时恶意替换全部可信路径/内容与任意 syscall 竞态，不声称抵御所有外部文件系统攻击。底层关闭证据使用可观察的 MockTransport 清理事件，不冒称实际外网连接或真实网络 FD 测量。

### 本轮完整门禁与来源

所有完整 argv/cwd/exit/耗时/执行时来源/日志哈希见 E 下同名 `.json`，原始输出为同名 `.log`。各门禁在本轮未提交源码工作树上运行，HEAD 为 a59137f，执行前后相同的生产 diff SHA-256 为 `bc409d83c229341950ef3ebf6b9174cc8b9ab22a2fadd1f5f96d69d5f9d9a869`；五叶和新测试的逐文件哈希另存于每次记录，提交后再按这些哈希核对，不把 dirty 工作树假称 clean 提交。

| 亲跑标签/范围 | exit 与结果 | 墙钟秒 | log SHA-256 |
|---|---|---:|---|
| `baseline-probes`，原四文件 23 探针 | 1；15 passed/8 failed | 7.947 | `9002406d54e70bea10c83cf8e8e1c2132cd869bf8f6741c2bef986ec2d4d4d79` |
| `final-original-probes`，原四文件/原断言不改 | 1；21 passed，2 项 R1 前置安全拒绝终止 | 7.680 | `3ef0c4550bca8cbe01d16e745e393e02b060145861654bdbf668062714344815` |
| `derived-r1`，精确获批衍生两项 | 0；2 passed | 2.809 | `810209ee101c8be14ab778d3357de00b896f8a49c2bbb30065fb4a180529bb72` |
| `final-boundary-regressions`，新增七项邻界 + rules/layering | 0；74 passed | 12.670 | `bb304debff56ffa2513439c567c40e00cbbd64deb96adb8392df688d8294a41a` |
| `final-targeted`，全 agents/server/tournament/rules/layering | 0；2923 passed，3 deselected，1 原 warning | 122.022 | `71819b335b5d65a1fe6a943301e24e40947aff10b341966ba874f4e66b9179f8` |
| `final-format`，ruff format --check | 0；446 files already formatted | 0.112 | `799d447a7516fd2f468ccd50e4718e03d8e155401fb80c5bd2b62245885d5d4c` |
| `final-ruff`，ruff check | 0 | 0.077 | `82b3e6a6c090a57601d22943bd23fca9218d1031dbe5a7b754092f9a156b4f18` |
| `final-mypy`，mypy src | 0；147 source files | 9.036 | `6cc51e6d734f69afc4b639a3379d25d6b00f3cd05159e86430b9b95bc9fb1745` |
| `final-diff`，git diff --check a59137f | 0 | 0.308 | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` |

中间新失败也未覆盖：`first-fixed-probes`/`second-fixed-probes` 留下暂停换回合窗口的失败；按公开接口补齐整局暂停后 `resume-focused` 通过。`boundary-regressions` 的唯一规则红是测试等待循环内直接 any 推导式，抽取具名函数后通过；早期 ruff 的 import/格式与测试语句数错误同样经具名函数整理，未加豁免。全部日志保留，不把中间失败替换成最终绿测。

本轮原 19 文件中仅五个 Arena 生产叶与本文报告有差异，其余十三路径原字节不变；新增四个同目录测试/子进程辅助文件，共 32 个仓内新测试。`protection.json` 记录本轮十文件范围、冻结范围排除白名单后的零差异、三生成物逐字节比较及各 Python 文件行数（仍全部 <400）。三生成物哈希仍与前文、a59137f、原基线全等。未重跑无关前端或 GUI；真实网络/模型请求与真实费用均为 0。

本节随追加普通提交交原独立审定向复验；新精确 SHA 与最终 clean 状态写入 E 的 `receipt.json` 和 worker_done，避免文档自引用 SHA。当前只报告作者修复与离线结果，不越权声称独立审/架构终审放行或真实 API 体验完成。
