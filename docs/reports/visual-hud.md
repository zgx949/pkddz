# 事项 64 · 原创三席斗地主 HUD

基线：`7dbae262981363f4393c8f594114dcb83ae52f9d`，分支
`guoxiang/visual-hud`，开始时 HEAD 一致且工作区干净。精确交付 SHA 由完成消息给出，避免报告自引用。

## 交付范围与行为

只改 `web/src/stage/overlay/` 展示与本线测试、`ArenaTable.tsx` 的可选展示透传，
新增 `arena/hud-facts.ts`、`arena/use-hud.ts` 与同名前缀测试，以及本报告。
`ArenaPage.tsx`、`ArenaStageView.tsx`、scene/audio/timeline/shared/backend、冻结
contracts/presentation/bridge/sync/render-seek、生成物与锁均未改。没有 main 租约、合入、push、PR、
真实模型请求、费用、密钥或演示服务变更。

- 左右农民、底部地主；顶部真实底牌/等待牌背和十五档全桌余牌，留出人物脸部空间。
  深绿、香槟金与橙金地主/青绿农民；中文与长模型名限制宽度。最终战报下移至人物脸部下方。
- 纸牌视觉按 `D > X > 2 > A > K > Q > J > T > 9 … 3`；真实同点按 ♠、♥、♣、♦。
  实核 `src/pkddz/core/cards.py` 的 `rank * 4 + suit` 编码，52/53 为小王/大王。
  未提供证据时只有点数，不画伪花色；`readHand` 仍按原输入输出中文无障碍描述，
  `formatTime` 及原 `.stage-card` / `.stage-score` / `.stage-seat` 展示钩子保留。
- 底牌只在非 CREATED 且有三个唯一合法 ID 时揭示；否则三张牌背。
  记牌器只数当前三席 `overlay.hands`，底牌已经属于地主，不重复加三张。
  CREATED 显示十五个 `—`、0 灰色、4 金色。明确标示“全桌余牌 · 观众视角”。
- 缺省文案“正式赛 · 固定分 ±2/±1”；无叫抢、底分、倍率伪造。战报仅读原分数。
- PASS、飞牌、炸弹/王炸/飞机/春天及顺子/连对提示，全部使用当前显式 clip/progress。
  Dealt 相机通常为零时长；可见发牌只消费同一 Dealt 事件已有 after-pause 的显式 progress，
  没有该区间时直接展开实际手牌。没有虚构 17/17/17、增加时间轴时长或自治 CSS 动画。

## 可选 API 与挂载状态

`overlay/hud-facts.ts` 精确采用已冻结的可选字段：`bottomCards`、`cardIdsBySeat`、
`lastMoveCardIds`、`turnTimer { seat, remainingMs, maxMs, frozen }`、`modeLabel`。
`StageOverlay` 和 `ArenaTable` 均接受 `hud?: HudFacts | null`，缺省仍可直接使用原 /stage。
上层页面本轮未挂载 hook；独占 fixture 已实际消费 `buildHudFacts` 和受控闹钟。

`buildHudFacts(view, live)` 在 view.timeline 内按 `state.overlayClipId` 找到原 overlay clip，
无需修改 StageState。将 live RefereeView 最新手牌反向补回 `seq > 当前 clip.event_seq`
的 ActionPlayed.card_ids；每席 rank 多重集匹配，所有当前手牌加已出牌恰好覆盖唯一 54 张后，
才输出具体手牌。待压制牌只取截止当前 seq 的最新非 PASS 动作，检查席位/牌型/主点/长度/点数，
且最多允许随后一个 PASS；任何不符整体退为手牌和出牌 rank-only。
不会拿最新同点动作覆盖历史 seek，不从两次 PASS 之前抓取“看起来像”的牌。

`useHud(view, live, { connected, clock? })` 是独立、尚未挂载的 arena hook：
只有 live 模式、running、playing、thinking_seat、turn_id、预算及同局匹配时推进。
按 `(game_id, turn_id, seq, budget.time_left_ms)` 锚定注入的单调时钟；剩余只向下到 0，
相同快照不会重置，暂停/停止/error/断联冻结，回放/缺席/缺预算隐藏，卸载取消 request。
闹钟组件只消费该值，以 ceil 显示秒、金色进度环、≤10 秒红色，冻结不自行推进。
没有时间轴写入、deadline 猜测或 StageOverlay 内本地时钟。

协调者最后挂载的最小例子（在已有 `view` 和 `snapshot` 所在 React 组件中）：

```tsx
import { useHud } from "./use-hud";

const hud = useHud(view, snapshot.live, {
  connected: snapshot.connection === "ready" && !snapshot.error,
});
return <ArenaTable view={view} hud={hud} />;
```

只需真实牌面、不需要计时时，可直接 `buildHudFacts(view, snapshot.live)`。

与 scene 线对齐的逻辑像素：左/右农民面板 `(54,360,418,246)` / `(1448,360,418,246)`，
底部地主 `(390,838,1140,185)`；顶部记牌器 `(480,166,960,129)`，底牌自 `(750,32)`。
人物脸部预留中央 `x≈500–1420, y≈310–500`；出牌落点区域 `x=520–1400, y≈622–770`。
该坐标是本线展示提案，旧 scene 的角色/镜头逻辑没有改动。

## 隔离与可复核证据

本轮所有日志/原失败/截图保留于 `/tmp/visual-hud-20261129`，不覆盖历史证据。
`commands.jsonl` 保存每个检查的完整 argv、cwd、exit、耗时、输出 SHA256；
`source-sha256.json`、`generated-byte-check.json` 与浏览器记录绑定输入及输出。

前端依赖由主仓 node_modules 完整独占复制，不是 symlink/hardlink 借用；inode 已确认不同。
Python 环境完整复制并解引用解释器到本轮独占目录，自己的 editable .pth 绑定本工作区 src，
运行时另设 `UV_PROJECT_ENVIRONMENT`、`UV_NO_SYNC=1`、`UV_OFFLINE=1`、`PYTHONPATH`。
HOME/TMPDIR/XDG/npm cache、Vite/Vitest cache、Chrome profile 与 build outDir 独占。
`protected-before.json` / `protected-after.json` 核验主仓包元数据与 editable/pyvenv 指纹不变。
主仓 dist、8427/PID7471、旧演示终端、数据库、ledger、manifest 与旧截图均未触碰。

使用既有 source-check.mjs 的原规则（400/40/5/88、无三目/显式 any），只重新绑定路径。
原 arena 扫描另原样保留范围；本轮新增 overlay 展示再按相同规则全覆盖，零豁免。
早期将冻结旧 overlay 测试/bridge 也列入的探针发现既有长行，原日志保留；这些文件未修改。

## 验收结果

本轮亲跑以下检查；完整命令与原输出均保留：

| 日志                        | 结果                                | exit |      秒 | 输出 SHA256                                                        |
| --------------------------- | ----------------------------------- | ---: | ------: | ------------------------------------------------------------------ |
| `full-delivery.log`         | 47 文件 / 505 = 原 466 + 新 39      |    0 | 39.7584 | `0604e3ba3fad9963dad1ae61ccc0d4c5e49d93fc838daf9080ba40d4b677c906` |
| `typecheck-final.log`       | tsc 通过                            |    0 |  2.3337 | `2551f2fc7ae9cd2c1bd4957ea21dd4a245e86e6cd099ae07f6426d4e40793c04` |
| `build-delivery.log`        | tsc + Vite 通过；独占 dist-delivery |    0 |  6.2769 | `43d52e98e195e0506a88fa9d0604970dc11639ab6e6d67f6cc12ebf3e8819fe7` |
| `gen-check.log`             | 三生成物逐字节匹配                  |    0 |  1.2490 | `7f49f155eccd67dc7c0cc2426e595f858dfc3384f6f37e4bb5e8e8c7c6acaae5` |
| `source-arena-original.log` | arena 原范围 42 文件，零发现        |    0 |  1.7672 | `a76ec6069b700aa52da2b1d940ec46ef0d7aa384f0e7aeb37d53f1bfd2c389f0` |
| `source-delivery.log`       | 本轮展示/新增测试 21 文件，零发现   |    0 |  0.2242 | `f496194c983eadc0ff710c5c786b310e366c930c41f7ce8c791de63e835612ff` |
| `browser-delivery.log`      | 13 状态记录；零 JS 错误/写请求      |    0 | 17.9814 | `abb9cc81d691052ba2fe79a66970fbce900246eb4698f0f351d3f4c2771d10b9` |
| `diff-check.log`            | 零空白错误                          |    0 |  0.2850 | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` |

新增 39 项包含 54 个 ID 编码/花色排序、每个真实快照的牌点守恒、空态、最大 20 手与长名、
真实历史逆回、同点后续动作不覆盖历史来源、错误来源整体退化、一个/两个 PASS、暂停/停止/error/
断联/回放与 clock 倒退/StrictMode/卸载、真实 Dealt 进度、显式特效边界与往返确定性。
既有 /stage 和 `?render=1` 无控件断言、首页手牌数/比分钩子断言均原样保留。

原失败完整保留：`targeted-first` 的新 CREATED 前提、`typecheck-second` 的新 helper 参数类型、
早期 source 长行，以及 `full-final` 的旧 CSS 类钩子。修正实现或新测试前提，没有修改旧测试。
`full-505` 在同时跑 build/Chrome 时，原 projection-compiler 内部 60000ms 子进程超时，
状态 null；原时限未改，随后只用 `--maxWorkers 2` 降低资源竞争，505 项全通过。
`SecurityError: synthetic rejected asset` 是既有 scene 失败路径测试的预期输出，完整保留。
构建仍有既有大 bundle 提示，没有改 chunk 警告阈值。

## 截图与观察

所有主截图由独占真实 Google Chrome/WebGL 在本轮 8476 fixture 获取；仅允许本地请求，
首页 fakeAPI 只有 GET，写请求数 0。Orca 内嵌浏览器也实际打开并实看了初版 1920 画面。
最终截图目录 `/tmp/visual-hud-20261129/screenshots-delivery/`，
Chrome `158.0.8127.88`。以下截图均实际打开实看（原分辨率与首页含义见 browser-records-delivery.json）：

| 截图                | SHA256                                                             |
| ------------------- | ------------------------------------------------------------------ |
| `created.png`       | `751217ee149787b0a83716ba2a78ea7f456ef5bb12e545af41255f69c3e99d15` |
| `opening-long.png`  | `621c51c65a6745502d98951d59f3310634ad6f7a8d19e5d4a8d3e73bfe40a9af` |
| `dealing-mid.png`   | `9245b0b009a0d8596bbc258cfb2bb72dd170aa4f237643ae6c8fe574acffd66d` |
| `play-flight.png`   | `a43464b7a3bbba00c361a7329a3fbad7bb25d67cf37b98b9a7bd8257158da059` |
| `pass.png`          | `a89ad533e1c094d930b4ea8adda8f95f4aa615ea26a62d74458708bcf476314b` |
| `bomb.png`          | `1dcac09aeb8a89f3c0731c270e970f374ebfc81d8c3451b1eee82249de18be86` |
| `spring-finish.png` | `dbbf1bfd276e60aef8351606c16f0e458896185b9fa45a307fea423c6c29dfaf` |
| `finished.png`      | `32cf21c6e5fe9af3c48f4b50173dd493b4c80f668df5b0a28a0ec85cd44d57bd` |
| `opening-1440.png`  | `e9e6f8dd7a4e2cb5017bd002f98dba33cdbda0aadf322f60f25d3e74b6d5be17` |
| `opening-1024.png`  | `538ec60139bc8dc2a107b0b1b4d10f7aaf234763df6db9ac2de08e99b93e2021` |
| `homepage-1024.png` | `38fd0d0b1a76a3cf36e346a1d2a785fb9a539506cf5937bed36d10dddc1c6cd3` |

`seek-return.png` 与 `remount-return.png` 同起始画面截图 SHA256 完全一致，
DOM 也逐字节一致；同时间往返和重挂载稳定。全部手牌位于 1920 stage 内，
1920/1440/1024 与实际 1024 首页无横向页面溢出。
发牌中侧席纸牌在已有 11ms 显式区间内展开，未越出 stage；地主真实最大 20 手没有增删。
最终炸弹文字与结算战报放在脸部下方；飞牌使用明确层级，经过底部手牌时不被面板遮住。首页截图明确是未挂可选 hook 的默认 rank-only 展示，
底牌为等待牌背、当前席闹钟 `--`；上层接线后再统一验收 live hook。

本轮独占服务验收后停止；重启本工作区 Vite 的 8476 端口即可复查。

fixture 入口：
`http://127.0.0.1:8476/src/stage/overlay/hud-fixture.html?sample=base&time=0`。
`sample=visible_resume&time=12` 是原 7–18ms Dealt 显式区间中的发牌进度；
`sample=base&time=4550` 是原 PASS，`sample=bomb&time=1050` 是原炸弹，
`sample=finished&time=34300` 是正式终局。`&long=1` 检查长名。
`?home=1` 挂真实 ArenaPage，但可选数据 hook 仍未挂载；浏览器仅注入离线只读服务快照。
fixture 另外提供 `window.hudSeek(time)`、`window.hudRemount()` 供确定性复查，生产入口不引用。

本轮没有重新验收协调者尚未合入的吉祥物、音频或叫抢线，也没有复用旧 screenshot 的绿结果。
复用的仅是仓内真实 backend-samples/public-prefixes 数据，以及已存在的 source checker 规则、
锁内工具和兼容断言。最终全量套件会亲跑全部既有 466 项。
