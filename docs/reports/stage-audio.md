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
