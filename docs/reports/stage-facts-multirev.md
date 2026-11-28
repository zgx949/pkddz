# 事项 41：同代事实刷新与完整覆盖多代重编译（作者交付）

作者工作完成；这份报告仅交付第一阶段 F1 + G2 最小实现和作者验证。原独立联调者仍需在交付 SHA 重跑原双页 repro/矩阵，再交 Gemini 终审及另授唯一 main 租约；本报告不关闭独立问题，不宣称 M5。

任务 `task_273b236a2632` / `ctx_df51ece55e11`，worker `orca_session_id:a1fad9b5-3c69-4e7f-a172-1b28cff12063`。本机，2026-11-29，Asia/Shanghai。

## 1. 精确对象、历史与授权

- 起始 HEAD/main：`00a8e04d876a3857d60097000920f7a6ee911240`；现有独立 Orca 分支 `guoxiang/stage-facts-multirev`。未创建额外 worktree/helper。
- 唯一设计依据：完整审读 Gemini 响应 `msg_a0c2b8b615f1`、请求 `msg_67b1a9ea8dad` 的 `/Users/lefthand/.orca/bots/bot/gemini-stage-refresh-overrides-ruling.md`，及原独立报告 `/tmp/t30-t31-product-integration-00a8e04/review.md`。
- 检查工作区、适用父目录与仓内 AGENTS：未发现适用文件；另读 bot 家目录 AGENTS（仅管理 bot 家目录），完整读 `docs/06-coding-standards.md`。没有新增规范豁免。
- 正常初始提交：`3329ec2065161d2f79012a763803c97ea44d1edd`，父提交为起始 HEAD。
- 中央单一写者随后提交 Q-025：`3bd656bd0a367afe2951ef9565b1d6daf3ad9dcc`，相对起点仅 `docs/QUESTIONS.md`。作者未写 QUESTIONS。
- 正常 `git rebase 3bd656bd0a367afe2951ef9565b1d6daf3ad9dcc` 后代码提交：**`a3a096565308d8b576531ab822615b313a8b3256`**。无冲突，range-diff 为 `3329ec2 = a3a0965`；前后 `src/tests/web` diff 为零字节。未 amend/reset，未写 main、push 或 PR。
- 最终报告提交是上述代码提交的正常子提交，仅新增本报告；精确交付/报告 SHA 记录于仓外 `final-provenance.json` 的 `head` 及 worker_done。所有最终业务检查实际 HEAD 为上面的完整代码 SHA，报告提交没有再次改代码。

新证据目录：**`/tmp/stage-facts-multirev-00a8e04-task41/`**。原始/重放历史见该目录 `source-provenance.json`、`rebased-provenance.json`、`rebase.log`、`rebase-mapping.diff`、零字节 `rebase-code.diff`；作者源码 patch 为 `author-source.patch`。

## 2. 实现范围与行为

| 文件 | 作者修改 |
|---|---|
| `web/src/stage/overlay/bridge.ts` | 实例内缓存、单调水位、完整结构去重、实例 subscribe/unsubscribe/dispose |
| `web/src/stage/overlay/sync.ts` | 增加 ready/精确 WS 身份守卫的 `refresh`，当前时钟立即 draw |
| `web/src/stage/StagePage.tsx` | 仅默认 loader 接 bridge.subscribe 及释放，保留自定义 loader 接口 |
| `src/pkddz/show/overrides.py` | keyword-only `expected_base_rev: int = 1`，完整覆盖重编译 |
| `web/src/stage/overlay/bridge.test.ts` | 原安全边界同时验证不通知订阅者，补缺 version/外层 game 身份探针 |
| `web/src/stage/overlay/facts-refresh.test.tsx` | 水位、结构、时钟、生命周期与真实 React 接线回归 |
| `tests/show/test_overrides_multirev.py` | 参数/目标零 TTS、全量替换、真实 RefereeTimeline 发布链及原事件保全 |
| 本报告 | 独立作者卡，不改中央登记 |

`Timeline.rev` 继续只代表覆盖发布代次。同 game/rev 的事实前缀可以增长，`maxEventSeq` 取全部 clips 的 event_seq 最大值，空集初值 -1。bridge 与 sync 共享在已批准 bridge 文件内的纯比较 helper：低水位直接忽略，同水位结构全等 no-op；对象键序无关，数组顺序和每个 own 字段均参与比较。同水位但内容不同仍按裁定接受。

bridge 的 origin、opener/source、精确五键、version=1、有限纯 JSON/schema/Q017、内外 game/rev 验证全部保留；接受后 immutableCopy、更新 cache、唤醒 loader、广播身份和不可变 Timeline。将原较长工厂闭包按缓存/等待/生命周期拆为同文件实例方法，保留 `load/ready/dispose` 签名，新增 `subscribe(listener): () => void`；没有模块级可变注册表或新生产 helper 文件。销毁会清订阅、拒绝 pending、移除 abort/message listener，且重复 dispose/退订安全。

`StageSync.refresh` 只接受未 disposed/disconnected、snapshot ready、与当前 WS-selected game/rev 精确匹配、通过既有 Timeline 验证且水位/内容符合上述规则的输入。替换为 immutableCopy 后只 draw 当前 PresentationClock；不 select、不 reset/calibrate、不 loading、不新增 ready、不改播放/暂停/镜头状态。postMessage 没有选局或切 rev 权。StagePage 仅默认 bridge loader 订阅，注入 loader 行为不变。

`apply_overrides` 精确检查 `type(expected_base_rev) is int` 且 >=1，再检查 overrides.base_rev 相等，再验证所有目标，之后才可能调用 provider。默认仍拒 base2；显式 expected2 接受 base2 并通过原 events + 本次全量 event_plans + `CompileRequest(..., rev=base_rev+1)` 编译出 rev3。没有基于已覆盖 Timeline 叠加或改输出顶层 rev。

06 核验：Python 全仓规则/分层及 ruff 通过；apply_overrides 共五个参数（第五个 keyword-only）。仓外 `length-check.mjs` 用 TypeScript AST 检查 bridge/sync 的全部 44 个函数体，最大 27 行、参数最多 2 个；结果在 `function-lengths.json`。StagePage 只增加订阅接线，不重构其既有页面函数。

## 3. 新回归证据与边界

| 验收项 | 作者实测 |
|---|---|
| 同 pair PLAYING→SUSPENDED | 使用已合后端样本的 seq≤4 前缀与 seq5 挂起事实；t2600 当前时钟刷新，播放/暂停两种状态均保持，身份/镜头保持，无 loading 通知、无新增 ready |
| 时钟不重置 | 让 monotonic clock 前进而不执行 rAF，refresh 必须采样当前时刻；已排定帧不变，暂停 anchor 不变 |
| 两道防旧水位 | bridge 单独验证缓存不回滚；sync 单独对更低前缀保持 snapshot 引用及零 draw |
| 重复零重绘 | 重排全部 JSON 对象键序后再次投递，无通知/clock read/draw；同水位内容变化则恰好一次 draw，源对象随后突变不影响快照 |
| 结构全等 | 比较任意嵌套 JSON、数组次序和 own `__proto__`/`constructor`；特殊键不丢失，数组次序变化可被发现 |
| WS 独占选择 | waiting/loading/load-error、跨 game/rev、非法 schema 的 refresh 均不选局/加载；React 默认接线也拒跨 pair；注入 loader 不受 bridge 刷新影响 |
| 安全边界 | 原 origin/source/extra/version/schema/Q017/循环/非有限 JSON 专测保留，新增 missing-version 和外层 game 不符，非法消息也零订阅通知 |
| 生命周期 | 实例隔离、退订、重复退订、dispose 后订阅/捕获回调不生效；卸载移除 message listener；断连后 refresh 无效；原 pending-load/断连/StrictMode 专测继续通过 |
| 默认兼容 | 原 test_overrides 默认 base2 拒绝仍通过；新参数拒 0/-1/bool/float/str/None/int 子类，版本不符零 TTS |
| 目标预检 | base2 全量 edits 中先放合法台词、后放非法 seq/类型目标，仍零 TTS |
| 完整替换 | rev2 含全部六类 edits，时长 21999ms；base2→rev3 只含新 marker 时 clips 完全等于原 base、时长回到 13598ms，原六类覆盖不累积，重放相等 |
| 真实公开发布链 | tests/show 内临时真实 SQLite + 公开 show + 实际 RefereeTimeline/read/save/文件 IO：base1→rev2→base2→rev3；读取最终文件为 base2/空 edits；过期 base1 实际 RefereeError.status=409，文件字节不变 |
| 原事件保全 | 纯编译事件逐项 model_dump_json 字节/hash 不变；真实链读取所有 events SQL 原始 TEXT 列为 bytes，含 payload_json/ts，前后逐列相同 |

真实链中的 PublicTimelineSource **仅为测试装配**，每次用公开 store.read_events/TypeAdapter 读原事件，再调公开 compile_timeline/apply_overrides；TTS 是现有确定性 FakeProvider，无真实语音/模型。它不冒充生产 G1 工厂、Control、共享引擎锁或 postcommit 接线。没有 server 生产修改。

本轮无 GUI、浏览器、前台轮询、唤醒 Mac、服务端口或 OBS 操作。以上 t2600 是作者确定性单元/React 验证，**不冒充原真实双页 t800 repro 的独立复验**；原联调者须在交付 SHA 重跑原 repro 与整套矩阵。G1/G3、媒体注册、Control、postcommit、serve、M5、AC12/3D/OBS 均无本轮完成结论。

## 4. 实际命令、exit、耗时与 HEAD

完整 argv 数组、cwd、子进程真实 exit、实测 wall、精确 HEAD、当时 tracked 工作差异 hash 逐次存于新目录 `commands.jsonl`，各 `<name>.log` 保留完整 stdout/stderr。表中时间为 runner wall，不混作 pytest 内部计时。最终组运行时 tracked diff 均为空；精确 HEAD 每列重复写全，便于脱离聊天审计。

Python 的实际环境前缀为 `env UV_PROJECT_ENVIRONMENT=/tmp/stage-facts-multirev-00a8e04-task41/env`，下表记作 `E`（完整真实数组仍在 commands.jsonl）。`R` 为本工作区根目录，前端 cwd 为 R/web。

| 证据名 / cwd | 实际 argv（E 按上文展开） | exit | wall 秒 | 精确 HEAD | 结果 |
|---|---|---:|---:|---|---|
| final-web-related / R/web | `npm run test -- --run src/stage src/director src/timeline src/shared src/routes` | 0 | 13.631 | `a3a096565308d8b576531ab822615b313a8b3256` | 24 files / 293 passed |
| final-typecheck / R/web | `npm run typecheck` | 0 | 2.401 | `a3a096565308d8b576531ab822615b313a8b3256` | tsc --noEmit |
| final-build / R/web | `npm run build` | 0 | 7.943 | `a3a096565308d8b576531ab822615b313a8b3256` | typecheck + Vite，238 modules |
| final-gen-check / R/web | `E npm run gen:types -- --check` | 0 | 0.775 | `a3a096565308d8b576531ab822615b313a8b3256` | 只读三产物，零 diff |
| final-python-related / R | `E uv run pytest tests/show tests/server tests/test_code_rules.py tests/test_layering.py --basetemp=/tmp/stage-facts-multirev-00a8e04-task41/pytest-final-related` | 0 | 13.302 | `a3a096565308d8b576531ab822615b313a8b3256` | 457 passed |
| final-format-check / R | `E uv run ruff format --check` | 0 | 0.148 | `a3a096565308d8b576531ab822615b313a8b3256` | 318 files formatted |
| final-ruff-check / R | `E uv run ruff check` | 0 | 0.162 | `a3a096565308d8b576531ab822615b313a8b3256` | all checks passed |
| final-mypy / R | `E uv run mypy src` | 0 | 0.484 | `a3a096565308d8b576531ab822615b313a8b3256` | 109 source files |
| final-pytest-default / R | `E uv run pytest --basetemp=/tmp/stage-facts-multirev-00a8e04-task41/pytest-final-default` | 0 | 98.203 | `a3a096565308d8b576531ab822615b313a8b3256` | 3869 passed / 62 deselected（默认排除 live/slow/perf） |
| length-check / R | `node /tmp/stage-facts-multirev-00a8e04-task41/length-check.mjs` | 0 | 0.274 | `a3a096565308d8b576531ab822615b313a8b3256` | 44 functions，27 行/2 参数上限 |

首次准备使用原锁 `uv sync --locked --extra server --extra llm`（独立 env，0/0.530s）和 `npm ci --no-audit --no-fund --cache /tmp/stage-facts-multirev-00a8e04-task41/npm-cache`（0/3.186s）。未改依赖或锁；使用通常本机 uv 缓存，npm 缓存独立。已合前端测试本身另调用 uv 并生成 ignored `.venv`，日志保留，不声称零缓存写入。安装 SDK 不代表调用真实模型。

保留的早期失败：

| 证据名 / HEAD | 实际 argv | exit / wall | 原因与修复证据 |
|---|---|---|---|
| format-first / `00a8e04d876a3857d60097000920f7a6ee911240` + dirty WIP | `E uv run ruff format --check` | 1 / 0.605s | 新 Python 测试三处需要格式化；原文副本与 `format-mapping.diff` |
| ruff-first / 同上 | `E uv run ruff check` | 1 / 0.604s | 同三处 E501；只对新增测试运行格式化，无豁免 |
| typecheck-first / 同上 | `npm run typecheck` | 2 / 2.153s | 新测试 filter 丢非空 tuple 类型、故意非法空 clips 未标明 cast；原文副本与 `typefix-mapping.diff` |

早期 stage-first 113 passed、show-first 29 passed、rules-first 42 passed、修正后的 typecheck/ruff，以及初始 clean 提交 `3329ec2065161d2f79012a763803c97ea44d1edd` 上的 293/457/3869 检查全部原样保留在 commands.jsonl/日志。dirty WIP 的 HEAD 字段只是当时实际基点，**不表示原提交未修改即可通过新测试**；其 tracked diff hash 未含尚未 add 的新文件，失败时新测试原文已另存。最终精确提交复跑才是交付通过依据。rebase 只引入中央 Q-025，仍在最终代码 SHA 重新完成全组检查。

## 5. 旧材料封存与保护文件

修改前和完成后对原 `/tmp/t30-t31-product-integration-00a8e04/` **全部树**分别做 manifest：递归记录文件 mode/size/SHA256、目录和 symlink 目标，不跟随 symlink；包括 source、env、npm 缓存、原脚本/输出/失败/截图。两份 manifest 共 **23,211 条**，逐字节相同：

- `old-evidence-before.json` / `old-evidence-after.json` / 最终再次封存的 `old-evidence-final.json` SHA256 均为 **`046cebda80c290e26e2887302506216bc3e794956bae41e356bfef2d889bd661`**。
- 不执行旧脚本，不改变旧输出，不清理旧资源；没有打开旧凭证明文，hash 过程只按字节计算摘要。
- Gemini 裁定 SHA256：`7b245e4cbb059e51d16e436837039f501ca3054a87d4e063bc03388e679279d8`。
- 原 review.md SHA256：`6b5ff564e5b9fbdac37323d4c5aebc42f18a2237699e4717bc2ad49d303ca454`。
- 06 SHA256：`9e6ad3033cad371b8a98dfa66ab90428af186d6b3e67aa49d05a10482b4df1b6`。

`source-provenance.json` 对起始精确 main、`rebased-provenance.json`/`final-provenance.json` 对中央 Q-025 rebase 基点分别核验 **444 个非作者白名单 tracked blob**，工作字节 git hash 与基点 blob 相等；列表逐项保留。base-tree.txt/rebase-tree.txt 是对应完整 git 树。作者 delta 仅上列八文件；相对初始 main 多出的 QUESTIONS 变动来自中央父提交，可由历史直接核对。

保护集合覆盖 engine/agents/store/server/cli、director/shared/routes/timeline/Vite、中央 QUESTIONS/PROGRESS/05、依赖声明和锁。未读取或修改未合 T21 分支。`git diff --check` 为0，最终 clean 与精确父链在 final-provenance.json。生成器运行 `--check`，三个实际工作文件均逐字节等于基点：

| 生成产物 | SHA256 | git blob |
|---|---|---|
| web/src/shared/types.ts | `6171639d9a2cc140d22a89acd9b3a36fa1051d21aaf04eacae5456f30bb3ee95` | `469d97f144e8e5647fea2f556c775d3da67b4bf2` |
| web/src/shared/contract-samples.ts | `53a7ab0bf7230f3096f9f2a872490ec97d5aa8c2d671bcddf437d2251012c45c` | `e5332acea07f23445cbc0a28aba8122f1ef13ee9` |
| web/src/shared/contracts.schema.json | `bca399751e3ab929a661702769322def8b3cafbd7de658e88abbc262c738d7ae` | `846eea2b14f21779e8f7bf7f6d213adb7790fdfb` |

## 6. 可重跑入口与后续独立验收

从一个已存在、源码与代码 SHA 相同且 clean 的 checkout 运行：

```sh
python3 /tmp/stage-facts-multirev-00a8e04-task41/rerun.py /tmp/stage-facts-multirev-replay-UNIQUE /absolute/path/to/existing/checkout
```

wrapper 拒绝已存在证据目录，校验当前 src/tests/web 相对代码 SHA 无差异，不创建 worktree、不 commit/rebase、不启动服务/GUI。它按原锁准备新 env/npm cache，逐项跑上述前端、Python 定向/默认及质量检查，保留 argv/exit/耗时/实际 HEAD/环境/完整日志和三产物摘要，任一失败最终非零退出。wrapper 本轮做静态语法检查，不再作为第三次完整运行；实际子命令已有两组 clean 提交运行证据。`evidence.py` 是本轮实际 recorder/sealer，`verify.py` 为实际保护/历史/clean verifier，均在新证据目录。

最终报告提交及新证据文件的摘要索引由该目录 `artifact-hashes.json` 和 `final-provenance.json` 提供。下一步仍由原独立联调者在含本报告的交付 SHA 重跑原双页同刻 t800 场景与既有矩阵，再由 Gemini 终审、协调者另授唯一 main 租约；作者不以本轮自测代替这些步骤。
