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
