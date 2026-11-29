# 事项 66：角色本地语音与轻音效（独立交付）

## 交付范围与冻结边界

基线：clean `7dbae262981363f4393c8f594114dcb83ae52f9d`，分支
`guoxiang/visual-audio`。仅新增 `web/src/stage/audio/**` 和本报告；最终精确提交
SHA 与 clean 状态由交付消息和证据 `final-status.json` 记录，避免报告自引用。

**本轮未接入生产。** 独立导出 `useStageAudio`、`StageAudioControl`、
`createStageAudio` 和适配器类型，供协调者终审后只在 Arena 控制栏统一挂载。
没有改 ArenaPage、ArenaStageView、ArenaTable、PlaybackControls、StagePage、
scene、overlay、timeline、shared、backend、依赖、锁、规则、评分或 show 时间轴。
无控件 `/stage`、只读大屏和现有演示均未接入声音。

## 行为与接口

- 构造、React 渲染、状态刷新均静音，无自动 Context 或媒体 IO。
  默认浏览器适配器拒绝 jsdom、无 WebAudio 与 `?render=1`；只在原生真实 click
  且浏览器仍有当前用户激活时创建/恢复 AudioContext。按钮支持键盘触发的原生 click。
  注入适配器可在确定性测试中提供时钟和运行时，无需真实浏览器全局资源。
- 消费真实 `StageState.audio` 的 `clip.payload.src` 与 `offsetMs`。
  已读生成的 `AudioPayload`、`ActiveAudio`、evaluate 与真实 timeline 样本：
  音频 payload 只有 `src/envelope`，没有 volume/source-offset 字段；音量来自本模块
  mount-time 选项，offset 是时间轴毫秒，不再隐式乘 rate。
- 只允许当前同源、规范 `/media/audio/<字母数字下划线短横线>.<wav|mp3|ogg|m4a>`。
  可接受同源绝对 URL，但下载前转为纯路径；拒绝跨源、协议相对、用户名密码、
  查询/hash、空白、反斜线、任何百分号编码、点段穿越和非白名单后缀。
  下载再次校验路径，禁止重定向、凭证和 referrer，检查音频 MIME 与 8 MiB 限制。
  不下载 envelope，不调用浏览器 speechSynthesis、网络 TTS、云或付费服务。
- `playing/rate/state.timeMs` 完全由调用方提供；`seekId` 须在每次显式 seek/replay
  时递增，包括同时间 seek。支持 0.25–8×、暂停/恢复、后向、跳转、重播、game/rev
  切换和同 seq 的克隆刷新。正常刷新只同步存在性，不重播同一句；自然结束保留本段
  tombstone，直到它不再活动。最多同时播放 3 条角色音频和 2 个轻音效。
- 每次 reset 先停止并断开旧节点、Abort 下载；迟到 decode 通过 entry 身份及 Abort
  状态隔离。解码迟延按注入时钟和当前 rate 补偿源偏移，已过期则丢弃。
  native buffer source 结束即清空 buffer；没有跨 clip 的解码缓存。
  静音、React 卸载、pagehide 都关闭自有 Context，释放节点、句柄和缓冲引用；
  pageshow 从新的静音控制器恢复，仍须真实点击。StrictMode 重挂载同样安全。
- 失败通过固定可访问 `role=status` 显示“本地声音暂不可用，可静音后重试。”，
  不回显异常、原始 URL 或后台正文；失败不阻塞对局、不按每帧反复请求。
  未主动成功重试前保留提示；旧 close/decode/reject 不能污染新一代状态。

轻音效是固定频率/时值的有限 sine/triangle 乐句：发牌刷刷、出牌落桌、PASS、
闹钟滴答、炸弹、王炸、飞机、胜利、落败。1× 每段不足 0.8 秒，无噪声循环。
语音增益上限为 0.22；每个音符峰值增益上限为 0.035，并有短起落包络。
`effectsVolume: 0` 独立关闭音效，整体“静音”关闭全部声音与 Context。

自动 cue 来自当前新跨越的 fx/角色动作/PASS 精确字幕或新的 DEALT 转换；
同一事件优先显式 sfx/fx，再考虑普通出牌，并限制并发。
初次观察、初次解锁、暂停、seek、rev/game 更换均不补播历史轻音效。
PASS 仅识别已有字幕的“要不起 / 不出 / 过 / PASS”，不从任意 idle 猜玩法。
初始 seek 到 DEALT 不补播发牌；任意跳过的短 clip 不扫描补播。

`soundEffects.payload` 是保留通用 JSON，**没有猜测 src/name/volume 键**。
可选 `resolveSoundEffect(clip)` 只由调用方按真实 clip 身份显式返回 `CueName`；
未提供或未命中则忽略该保留轨。不会对任何 sfx 字段自动发起资源 IO。

## 协调者最小消费示例

以下为接线示意，本轮没有修改任何消费页面。`stageState` 是已有纯 evaluate 结果，
`seekCommandId` 是 UI 显式 seek/replay 指令计数，不要使用每帧时间或 seq 代替。
同一个挂载周期中的 options 固定；需要换音量配置时重新挂载该控制器。

```tsx
import { StageAudioControl, useStageAudio } from "../stage/audio";

const audio = useStageAudio(
  {
    state: stageState,
    identity: { gameId: timeline.game_id, revision: timeline.rev },
    playing,
    rate,
    seekId: seekCommandId,
  },
  { voiceVolume: 0.8, effectsVolume: 0.5 },
);

// 仅由协调者挂到 Arena 控制栏；不要挂到无控件 stage/只读大屏。
<StageAudioControl audio={audio} />;
```

无需 React 时 `createStageAudio(options)` 提供独立的 `update/enable/mute/dispose`、
稳定 `getSnapshot` 和 `subscribe`。只把真实按钮事件的 `nativeEvent` 交给 enable。
调用者自己持有该实例并保证最终 dispose；React hook 已处理卸载和页面生命周期。

## 确定性测试与真实浏览器证据

证据根目录（下称 E）：`/tmp/stage-audio-66-20261129/evidence`。
所有执行记录的完整 argv/cwd/exit/耗时/输出 SHA256 在 `E/commands.jsonl`。
输入脚本、原始日志、旧失败、截图与 JSON 均保留，未覆盖旧红或放宽断言/时限。

新测试 71 项覆盖路径规范化陷阱、MIME/大小/下载选项、实际源 offset/duration/rate
参数、音量、同 seq 刷新、暂停/后向/同时间 seek/replay、rev/game、右开端点、
晚 decode/过期/旧 entry/Abort/reject、unlock 取消、关闭失败隔离、节点回收、
StrictMode/pagehide/pageshow、控件可访问性和全部 cue 算法/事件推导。
原 44 文件 466 项未改，新增 5 测试文件，总计 49 文件 537 项通过。

| 执行及日志                                                                                 | 结果                             |      秒 | 输出 SHA256                                                        |
| ------------------------------------------------------------------------------------------ | -------------------------------- | ------: | ------------------------------------------------------------------ |
| 原测试 `vitest run --exclude src/stage/audio/**`，baseline.log                             | 466/466，exit0                   | 22.6214 | `afe4b0d802b0b1597d8408656fdb5fbc547bcc52c4166db788b9c6f9e83dd7fb` |
| `vitest run`，full-delivery.log                                                            | 537/537，exit0                   | 28.4277 | `748930e6b9b179000c7f4e99c4bf5a3afdab3e46dd1aa7ad614e2c0e97bb3806` |
| `npm run typecheck`，typecheck-third.log                                                   | exit0                            |  3.0784 | `2551f2fc7ae9cd2c1bd4957ea21dd4a245e86e6cd099ae07f6426d4e40793c04` |
| `npm run build -- --outDir /tmp/stage-audio-66-20261129/dist-delivery`，build-delivery.log | 含最终 typecheck，exit0          |   4.291 | `cc9663d1749507b6e27dbbe45bb2b94b6a1749c9e5dd34b99fb1692362f8c8ea` |
| `npm run gen:types -- --check`，gen-check.log                                              | 3 生成物无变化，exit0            |  0.6977 | `7f49f155eccd67dc7c0cc2426e595f858dfc3384f6f37e4bb5e8e8c7c6acaae5` |
| `npm run gen:types -- --out-dir /tmp/stage-audio-66-20261129/generated`，gen-temp.log      | 临时再生字节一致，exit0          |  4.7642 | `4d0efb556e8da006fa87a36f99deff54390b0d01925f9dfcd3295b09b7d271c0` |
| `node /tmp/stage-audio-66-20261129/source-check.mjs`，source-delivery.log                  | 20 个 TS/TSX/CSS，0 发现，exit0  |  0.3973 | `a6b12302128ffa706a9fa5217cd32f485241a53274519f76b43efdbb7c16fbb7` |
| `node /tmp/stage-audio-66-20261129/browser-delivery.mjs`，browser-delivery.log             | 真实 Chrome/WAV/合成/回收，exit0 | 12.7368 | `676853a76dab9b272b13b497712a33f7bcd2ba0204f0bb3fd67fff8f47743eed` |

源码规则复用既有 `/tmp/arena-frontend-fix-4a05e2b-20261129-153653/source-check.mjs`，
仅将扫描根改为本卡目录并递归收集：400 行、函数 40 行、参数 5 个、88 列、
无三目、无显式 any，零豁免。生产源码与浏览器前后源码清单、测试源码清单绑定。
完整输入/产物 SHA256 另在 `E/artifact-hashes.json`。
本报告用独占副本内 Prettier **3.10.1** 格式化和检查；diff/范围审计见最终日志。
不重跑与本卡无关的全仓 Python。原 scene 测试的预期 synthetic SecurityError 和
构建既有大 bundle 提示均保留，退出码为 0，没有修改阈值。

真实验证入口为 `web/src/stage/audio/fixtures/smoke.html`。
使用独占本机 Chrome `158.0.8127.88`、独立 profile/HOME/TMP/cache，
由独占 Vite 仅映射 `/media/audio/fixture-voice.wav` 到本卡 WAV；未访问现有后端。
为了满足独占 Chrome/Profile 条件，没有复用 Orca/用户的共享浏览器实例。
Vite 与 Chrome 在 finally 关闭，`browser-delivery/browser-cleanup.json` 确认
`serverListening=false`；没有停止或修改原 8427/PID7471 演示。

WAV 是本机离线 `say -v Tingting -r 170 --file-format=WAVE
--data-format=LEI16@22050` 生成的原创测试台词“三。要不起。再来一局。”，
单声道 PCM16，22050 Hz，59178 帧，2.6838095 秒。
这仅是可重复的本地测试资产，前端实现不调用 say 或任何 TTS。

`browser-delivery/browser-results.json` 记录了实际 AudioContext、原生 buffer source、
振荡器、ScriptProcessor 输入样本与结束时间，而非仅断言调用次数：

- 真实 click 前：0 Context、0 音频 fetch；脚本 `.click()` 同样不能解锁。
  首次 Context 构造时浏览器用户激活为 true。
- 1×：实际 source offset 0.08710 秒，剩余 2.59669 秒，Context 时间实播
  2.59467 秒；与预期差约 0.00203 秒。
- seek 到 600 ms 后 2×：实际源 offset 0.58000 秒（包含解码迟延），
  剩余 2.10379 源秒，Context 时间实播 1.056 秒；与剩余/rate 差约 0.00410 秒。
- 后向回放建立第 3 个源，暂停后 stop=1、disconnect=1；原两个源各自然结束且
  disconnect=1。默认重复刷新没有额外声源。
- 374784 个实际处理采样中 270539 个非零，测得峰值 0.124626；
  9 类轻音效共 28 个真实振荡器，全部结束并各断开一次。
- 静音关闭 Context；实际导航 pagehide 同步取消正在播放的源、断开节点并请求
  Context.close，新页面零自动 Context。
- `?render=1` 为 0 Context、0 音频 fetch，按钮禁用。
  将合法同源 WAV 请求改成 404/HTML 后，页面显示固定中文提示，没有泄漏正文，
  对局播放控件仍可用且没有创建 buffer source。

**未进行主观试听。** 上述证明真实解码、音频处理、源时长、节点发声链路与释放；
不声称听过扬声器输出或已经完成生产 Arena/现有真实角色资产端到端验收。
已实看 `browser-delivery` 的 1440×1000、1024×768 静音及失败截图：按钮、提示均在
首屏且无截断；旧 `browser-final` 的相同三类截图也已实看。

## 失败保留、隔离与交付状态

`targeted-first.log` 原失败完整保留：恢复测试仍让 load 永远 reject，却期待失败提示
消失，1 红/51 绿。只在恢复步骤将 mock 改成成功解码再检验恢复；实现没有吞掉失败。
`source-first.log`、`source-third.log` 保留拆函数/行宽前的发现；没有改规则或加豁免。
首次暂存 diff 的末尾空行失败在 diff-final.log 保留，去除空行后以同源码重新完成 537 项、构建和真实 Chrome，并通过 diff-delivery.log。首次 say 缺少 WAVE 文件格式参数的错误另保留在 `say-first-attempt.json`，最终命令成功。

依赖为完整独占复制：web/node_modules 13896 个普通文件、25 个内部工具链接，
与主仓无共享 inode、无指向外部的链接。Python 环境完整复制到专属目录并复制
解释器可执行文件；仅离线 UV_NO_SYNC/UV_OFFLINE 加本工作区 PYTHONPATH 做类型导出，
未 install/sync 任何受管环境。隔离证据见 dependency-inodes/dependency-isolation JSON。

`protection-before/after/comparison.json` 记录 20 个受保护 worktree（含主仓）的 HEAD、
tracked diff 和依赖文件内容指纹。主仓 HEAD/clean 与 13819 个非缓存依赖文件内容
前后一致，其他作者的依赖指纹也一致；并行期间 bidding 作者提交、HUD/mascot
tracked diff 的自然变化已如实列出，未宣称其他作者工作树完全不变。
本线未写这些工作树、旧证据、T31、manifest/SQLite/ledger、主仓 dist 或共享文档。

三生成物与基线/当前/临时再生完全一致，详见 generated-byteproof.json。
源码/browser/build/test 证据与最终 Git blob 对应关系见 final-source-binding.json。
无 helper/worker、无 main/merge/rebase/push/PR、无真实 API/付费/凭证操作。
剩余仅为协调者独立审、架构终审、统一 Arena 控制栏挂载与生产实测。

## R1：独立审三个 P2 修复追加

本节更正首轮对关闭失败和下载边界的覆盖不足，首轮通过记录不覆盖这三个反例。
基线是原作者分支 clean `404c70d94c1e2bcc8bce5371e4f944893e703549`，正常追加提交，
不 rebase、不改 main。最终 SHA/clean 仍记交付消息及本轮 `final-status.json`。
独立审来源为 `/tmp/review-stage-audio-66-fcb5c0/review.md` 与 receipt；本轮作者证据根
为 `/tmp/stage-audio-66-fix-20261129`（下称 F），日志目录为 `F/evidence`。

### 旧输入、旧红和本轮修复

开始前完整阅读独立审报告、receipt、原浏览器和真实编译探针。
在 clean 404c70d 上，先机械复现三原反例，再改源码：真实 Context 为
`[running, closed]`，无 Content-Length 的流完整写出 12582912 字节后才拒绝，
原真实反春时间轴产生 `[win]` 而原断言要求 `[lose]`。
`reproduce-browser.log` exit1（5 绿/2 红）、`reproduce-compiler.log` exit1
（1 绿/1 红）及 `clean-baseline-source.json` 绑定该原源码和输入。
原报告、receipt、全部旧输入/日志/脚本在 F/original 逐字节归档，哈希为
`original-hashes.json`；旧目录从未写入。原探针只替换工作区和输出根，
机械差异在 mechanical-diff、final-original-mechanical-proof 等文件。

P2-1：新增每个控制器独有的 `RuntimeCleanup`，退役 runtime 在解绑 active 引用前
进入保留表，只有 close 成功才删除。相同 runtime 的未结束关闭任务去重；失败后不定时
重试，由下一次明确 mute/dispose 收尾。已经 disposed 的对象仍允许这些收尾动作，
不会因早退永久失去重试入口；旧失败沿用 generation 隔离，不污染新 enabled session。
收尾只针对本控制器已保留的对象，并跳过当前 active，不扫描全局 Context，不关闭
其他控制器资源。持续关闭失败仍保留待收尾条目，需要后续显式生命周期动作；没有无限
自动重试。原节点停止、Abort、buffer 清空逻辑保留。

真实原公开反例最终按原断言通过：第一次原生 close 故障解除后，dispose 重试旧
Context 并关闭新 Context，实际状态 `[closed, closed]`，尝试数 `[2,1]`，两条源均
停止、断开且清空 buffer。仓内补了失败后恢复、并发去重、disposed 后再试、同步抛错、
旧拒绝与新/无关 session 隔离、关闭失败时旧 decode 迟到仍取消的回归。

P2-2：去掉全量 `response.arrayBuffer()`，使用 reader 逐块累计实际 body 字节；
`size > 8*1024*1024` 的首个 read 后进入取消路径，不把超限块加入保留数组，不再 read，
不会到达聚合返回或后续音频 decode。取消 Promise 的成功/失败被观测，finally 移除
Abort 监听并 releaseLock。Abort 可取消挂起的 read；无 body 或读取异常安全拒绝，
没有无界 fallback。Content-Length 仅作额外提前拒绝；路径、MIME、redirect、凭证、
referrer 与固定中文 UI 脱敏策略不变。合法上限包含等号，测试覆盖恰好 8 MiB、8 MiB+1、
超大首块、64 KiB 与 1 KiB 分块、长度头低报/超标、取消自身拒绝、reader 异常及释放。
跨 realm 字节用 ArrayBuffer.isView 和 Uint8Array tag 验证，兼容原 jsdom/Node Response。

P2-3：spring 不再固定映射 win，而是读取 seat 0 的真实 win/lose 角色结果，缺少结果
姿态时仅从终局正式比分选取；没有结果则不凭空播放胜利音。同 event_seq 的优先级/去重
保留，因此反春 lose 不会被相反 win 抢占。没有修改 wire、show、正式积分或游戏规则。

独立原合法事件在私有临时数据库中经真实 GameEngine 再次提交并 fold 核对，再经真实
compile_timeline 重生；anti-spring 原事件、时间轴及默认时间轴与独立原输入字节一致，
详见 `recompiled-byteproof.json`。另用同一真实引擎合法打出地主春天，正式分
`[2,-1,-1]`；原农民反春为 `[-2,1,1]`。仓内两个完整 JSON fixture 来自这些编译输出，
不是手改 StageState。原 compiler.test.ts 的断言未改，和原 7 个状态探针合计 9/9 通过。

真实 Chrome 新增终局验证在上述编译输入上记录到唯一 `[lose]` / `[win]`，分别为 3 / 4
个实际振荡器，全部结束并断开，非零样本分别为 16034 / 20973，峰值约 0.01749 / 0.01727，
Context 最后均 closed。已有 WAV 也按合法哈希路径映射；仅透明记录 native adapter 的
cue，仍调用真实 WebAudio，不以 mock 调用次数代替发声链路验证。截图已实看。

### P2-2 协调者验收前提修订与原红分列

协调者回复 `msg_ad3e3454f4e9` 批准衍生判定：原服务端每 2 ms 写 64 KiB 的队列计数，
不能当作客户端实际 read/保留/拼接/解码字节数，不能要求不可控的网络已写数据永远只多
一块。**8 MiB 上限和其他边界没有放宽。** 上限约束接受/保留/拼接的音频，不宣称限制
浏览器、内核和 TCP 的所有缓冲总占用。

原件最终仍完整复跑，`browser-original-final.log` exit1：6 绿/1 红。
P2-1、键盘用户解锁、迟到 decode、redirect、无 WebAudio、只读入口原断言都通过；
服务端“一块”断言仍红，实际为 8519680 字节、finished=false、cancelled=true，
没有完整下载到 12 MiB。原输入/断言/阈值和红日志逐字节保留，**不称全原探针绿**。
旧源码完整下载 12 MiB 的负面对照仍绑定 reproduce-browser.log，未换成新源码伪造旧红。

衍生副本 `browser-stream-derived.mjs` 只替换这条无效前提，并加无等待/限速的被动 reader、
实际分块 push、聚合分配观测；其他输入、故障、断言和时限保留。
最小差异在 `approved-derived-diff.patch`，独立观测在 `stream-observer.mjs`。
`browser-stream-derived.log` exit0、7/7，通过的可核记录为：

- reads=255，firstOverflowRead=255，chunkSizes 和 acceptedChunkSizes 全量保留。
- cancelAt=8454137，cancelCalls=1，cancelOutcome=fulfilled，readAfterOverflow=0。
- 实际 acceptedChunksBytes=8388608，超限块未加入，joinCalls/joinedBytes/
  allocatedAudioBytes 均为 0。
- release=1，lockedAfterRelease=false，reader EOF=false。
- 服务端 8519680 字节、finished=false、cancelled=true，在 12 MiB/EOF 前收到取消。

详细记录在 `derived/evidence/browser-independent/stream-reader.json` 和 results.json。
之前原串行红（after-serial）和仅加观测后原断言 7/7 的诊断绿（after-diagnostic）各自保留；
不以诊断绿证明原串行红的确定根因。此处是协调者验收前提修订，原独立审仍须使用精确
新 SHA 复核流式边界，不能把本作者证明当成独立复审通过。

### 全量门禁、旧音频回归与隔离

基线原 537 项首先通过；原 49 个测试文件 SHA256 均未变化，证据为
`original-537-tests-byteproof.json`，原 466 和原音频 71 项断言全部保留。
本轮在新目录增加 20 项（cleanup 5、stream 11、result 4），最终 52 文件 / 557 项通过。
source-rules 扫描 24 个 TS/TSX/CSS，400/40/5/88、无三目/显式 any，零发现、零豁免。
build 包含最终真实 tsc；gen 检查及临时再生三产物字节保持不变。
无全仓 Python 无关重跑，真实 Python 仅生成上述合法临时输入及读取类型契约。

旧浏览器回归仍证明：真实 click 前及 render 模式零自动 Context/音频 IO，真实点击后
合法 WAV 解码、1×/2×实际时长、后向回放、暂停、9 类短音、静音、404 固定提示、pagehide
回收均通过。1×实播 2.68267 秒，2×剩余源秒 2.12179、实播 1.06133 秒；
386048 处理样本中 274356 非零，峰值 0.124626，28 个振荡器均释放。
实际 HTTP Abort 的首请求 sent=false/cancelled=true，旧 Context closed 且无源；
新 session 请求一次、正常播放并清空 buffer，最后两个 Context 均 closed，页面无错误。
旧场景 1024 静音/失败及真实春天/反春截图已实看。

中间失败也完整保留：targeted-first/second 是新跨 realm 字节检查误拒原 Response 的红，
修复实现后原断言转绿；typecheck.log 是新 JSON fixture 的 TS 字面量拓宽转换错误，
修正新测试的类型转换后真实 tsc 通过，没有改 tsc 或旧断言；source-first 是新文件行宽红。
曾误将 browser-result-cues 提早启动，和 browser-fixed 短暂重叠，该组不计本次串行验收；
其中一次键盘场景原 30 秒超时的原因未确定，不归因模块或重叠，也未修改原时限。
随后全部结束，使用新独占 profile 完成有 started_utc/finished_utc 的串行验证，
顺序及无交叠核对在 `serial-validation.json`，旧日志不覆盖。

沿用本作者真实独占 node_modules，13928 普通文件与主仓无共享 inode/外部 symlink；
本次另完整复制私有 Python（14925 普通文件及独占解释器）与 Playwright（116 文件），
HOME/TMP/cache 全新隔离。UV_NO_SYNC/UV_OFFLINE/PYTHONDONTWRITEBYTECODE 与本工作区
PYTHONPATH 绑定，无受管环境 install/sync。保护前后、依赖、生成物与源码/提交绑定见本轮
对应 JSON；所有原独立证据的末次哈希复核仍须一致。所有本轮 loopback/server/profile 均
由各脚本 finally 关闭，未操作 8427/PID7471 演示、真实 API、费用、凭证或其它作者资源。

**生产仍未挂载，未主观试听。** Arena 调用方 seekCommandId 与有效 rate 是协调者待冻结
的另一项集成契约；本修复没有修改 Arena/playback/live-progress 或自行接线，不声称生产
音画同步完成。剩余为原独立审复验、架构终审及协调者统一接线验收。

### R1 执行回执

以下为本轮作者亲跑；完整 argv/cwd/exit/耗时/HOME/TMP/cache 与输出 SHA256 均在 F/evidence/commands.jsonl，未把原审或首轮作者通过外推成本轮通过。

| 日志                           | 结果                                      |      秒 | 输出 SHA256                                                        |
| ------------------------------ | ----------------------------------------- | ------: | ------------------------------------------------------------------ |
| reproduce-browser.log          | 原源码 5 绿/2 红，exit1                   |  4.9822 | `974335987fd95513b3039a5f409420b98764e4b05be26cc9d6280892088de933` |
| reproduce-compiler.log         | 原源码 1 绿/1 红，exit1                   |  0.5364 | `111a33a8e99ea91591fa211c6e410456a299311b7c3fce6d1104fd6455b9f2f2` |
| baseline-537.log               | 原 537/537，exit0                         | 19.0530 | `e65fe2a792101a646b793f24397180007b2b1d9922dbd108956099e57465d728` |
| full-final-approved.log        | 最终 557/557，exit0                       | 24.3559 | `a02eb84dfb0d4a7402248809fec40225e192f09156ccd9df88f381a10a30eac0` |
| typecheck-fixed.log            | 真实 tsc，exit0                           |  2.4587 | `2551f2fc7ae9cd2c1bd4957ea21dd4a245e86e6cd099ae07f6426d4e40793c04` |
| build-approved.log             | 含最终真实 tsc，exit0                     |  9.0917 | `0c1c128474b654d1e66a9bd508536da6cc10c49227651d7690dbf217f2ec0ac8` |
| gen-check-approved.log         | 只读三生成物，exit0                       |  0.7783 | `7f49f155eccd67dc7c0cc2426e595f858dfc3384f6f37e4bb5e8e8c7c6acaae5` |
| gen-temp-approved.log          | 独占临时再生字节相同，exit0               |  0.5680 | `2d7f8a98563012a8ccc3a4008033a9b52669de57e08d14924b7381b96ae9f48e` |
| source-approved.log            | 24 文件零发现，exit0                      |  0.4728 | `ddf8007935ebc1dbbec166c5e586c0fb09dfd20350b80f368803183b49bbfb2f` |
| probes-fixed.log               | 原编译与状态断言 9/9，exit0               |  0.5121 | `15a0756f630b11f7a32964da8257eb150f54c91f01f7d694b3f286218cd451f1` |
| browser-original-final.log     | 原件最终 6 绿/1 红，exit1（阈值旧红保留） |  6.4010 | `7c20f8bf56dbb5896f0e9e66ed14d6735e73c04862d703574eeb28ae014a7307` |
| browser-stream-derived.log     | 协调者批准的衍生 7/7，exit0               |  5.6470 | `99460ab1c612504e065f740a430acd0c27358840efe083b661bf6f151f91284c` |
| browser-result-cues-serial.log | 真实春天/反春结果音，exit0                |  2.6399 | `9977660c47c49fbf754270bdcd98aeb3a1de4770ed81c3d7ba6e5449c589bd48` |
| browser-old-scenes.log         | 原 WAV/时长/seek/rate/音效/回收，exit0    | 10.8952 | `0520138c6d7d12ec46594c3f861422a1a566ba1b62c72b6274d215e6b54ec582` |
| browser-http-abort.log         | 真实 HTTP Abort/新 session/回收，exit0    |  4.7043 | `db84ef6a52721dcb47ee24350efd2f29a3970741dc4733d17effb0cf9cb89f9d` |
| final-audit.log                | 原件/源码/隔离/串行/资源核对，exit0       |  0.2041 | `46f4204c673781d0de1ecf3de1d61d8c0bf3372d24c64c10f745830ee3cfc384` |

最终保护比较：开始 24 个受保护 worktree、结束观察 26 个；main 的 HEAD、tracked diff、依赖、dist、三生成物全部一致，所有开始已存在的受管依赖和生成物指纹一致。review-visual-hud/showmatch-s1/visual-hud 的本地作者变化逐项记账，arena-dealing-window/review-showmatch-s1 为新观察根，没有起始指纹，不宣称其前后相同。155 个原独立文件及其归档逐字节一致；49 原测试文件、28 当前音频源码/fixture 与浏览器前后清单一致，最终与提交 Git blob 的绑定见 final-source-binding.json。本报告继续由锁内 Prettier 3.10.1 检查，最终 scope/diff/clean 见交付回执。

## 串行合入收口：独立模块，尚未统一挂载

本追加保留精确 `0e1d06b6e4aa5f41a9364b5559ff53a8f86e1d8e` 报告完整字节前缀，
28 个音频源码、测试和 fixture 的 mode/blob 全部冻结，不修改原 537 项断言。
初审三个 P2 已由原独立审查者在该精确 SHA 亲跑关闭；来源为
`/tmp/review-stage-audio-66-recheck-fcb5c0/review.md` 与同目录 `receipt.json`。
旧 Context 关闭失败、流完整读 12 MiB 和真实反春误响 win 的原红仍完整保留。
原服务端“一块余量”断言在复验仍为 6 绿/1 红；reader 首次超限即取消的衍生
7/7 是协调者批准的验收前提修订，不称全部原探针绿，也不声称限制所有浏览器或内核缓冲。

Gemini 对上述精确 SHA 的 29 文件整卡只读源码终审已通过，协调者回执
`msg_a25f2baa4061`；其归属是源码终审，没有亲跑本轮测试或浏览器。
本次串行合入复用原独立审精确 28 blob 对应的真实 Chrome 资源回收、reader、结果音、
合法 WAV 时长与非零处理、HTTP Abort 和只读静默证据；没有把复用结果称为本轮亲跑。

前文“seekCommandId 与有效 rate 待冻结”的时态已由事项 71 冻结契约取代，原文不删改。
契约入口为 `/Users/lefthand/.orca/bots/bot/arena-hud-audio-integration-frozen.md`：
仅 ArenaHome 统一挂一套 hook/控件；audioSync 默认 false，真实用户启用且 enabled 才
开启；live 在 audioSync 下采用稳定用户 rate 并保留 advance，公开 presentationRate
与显式重定位 seekCommandId，普通 tick/seq 尾扩展不递增。该契约尚待事项 71 实施，
本次没有修改 Arena、playback、live-progress 或挂载任何生产入口。

本轮独占串行合入回执入口为 `/tmp/stage-audio-main-ctx_32a7810f695f/receipt.md`
及同目录 `receipt.json`；实际提交 SHA/tree、真实 ff-only 输出、双侧门禁、完整
argv/cwd/exit/elapsed/日志哈希、私有依赖与解释器加载证明、原报告/PROGRESS 前缀证明、
外置构建清单和保护比较均在那里记录。实际合入与门禁事实只在完成后追加。
本报告继续整篇使用锁内 Prettier 3.10.1 检查，仅排版新追加段；旧红与旧前缀不改。

**未主观试听，尚未接入生产页面，尚未完成生产音画端到端验收。** 统一挂载、真实角色
媒体与联合运行验收仍属事项 71；本轮没有切换演示服务或调用真实付费模型。

### 已发生的合入与双侧门禁事实

2026-11-29 已在实际 `/Users/lefthand/pkddz` 从 clean `7dbae262` 执行真实
`git merge --ff-only 137f7752c4e7105710dbb823f7fb6e1ab9898b25`，正常保留两笔作者
提交及追加文档提交，没有 rebase、amend、reset 或 squash。第一次快进后作者分支与
实际 main 均 clean、同 SHA/tree；完整 argv/stdout/exit/elapsed/父链见仓外回执。

该候选在作者实际源码和合后实际 main 源码各亲跑 52 文件 / **557 项**（466+91），
原 49 测试文件的 537 项断言逐字节保留；双侧真实 typecheck、含 tsc 的外置 build、
gen:types --check 及私有临时再生、24 文件源码规则、报告整篇格式与 diff 均通过。
三生成物与 7d/0e/工作树/临时再生一致。PROGRESS 旧整篇 Prettier exit1 原日志保留，
新增唯一事实行另配标准表头做独占片段 check0 且 ignored=false，不借此声称旧整篇变绿。

本轮完整物理复制 node_modules、Python 框架/stdlib/site-packages 与私有 venv，两个
Mach-O 启动器在副本内重绑定并签名；直接及 uv 实际运行的 DYLD images、prefix、
stdlib、site-packages、PYTHONPATH 已核对，pkddz 绑定每侧真实源码，无 install/sync。
真实 npm 脚本通过私有 script-shell 优先执行私有工具；冻结源码导入与投影子进程仍可能
只读实际仓库的依赖，保护清单核对这些路径没有写入。冻结投影测试的精确 mkdir/mkdtemp
缓存前缀通过已批准仓外 preload 重定向到本轮私有完整依赖的 .cache，未改测试、tsc
命令或 30000/60000/65000 ms 时限。HOME/TMP/npm/Vite/cache 与构建产物全部独占。

本段与 PROGRESS 新行采用普通文档提交；最终候选和再次 ff-only 后实际 main 的同一
精确 SHA/tree、再次双侧 557 与全部门禁、源码/产物全文件哈希、保护/clean 结果记在
仓外 receipt，避免为自引用最终 SHA 改写已提交报告。本轮没有覆盖任何旧 web/dist、
切换当前演示服务或接入生产页面，统一挂载与生产音画联合验收仍待事项 71。

### 本轮仓外格式检查前提更正

最终候选的首轮代码门禁仍为 557/557 及 typecheck/build/gen/source-rules 通过；
随后回执检查发现，从仓库 cwd 传入 canonical 仓外路径的 Prettier 片段检查虽 exit0，
但 file-info 为 ignored=true，因此此前片段格式通过不能计入验收。该原日志与 runner
exit1 完整保留在本轮仓外 logs，不改源码或断言修绿。
改在该独占临时目录作为 cwd，以片段相对路径运行锁内 Prettier 3.10.1，先确认
ignored=false，再实际格式化/检查标准表头和唯一新行，最后仍为 ignored=false。
只更新获准新增行的排版，PROGRESS 旧完整字节前缀和历史 whole exit1 均保留；
最终普通文档提交以这一有效片段检查和再次双侧门禁为准，详见仓外 receipt。
