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

## R1/R2 复审修复追加

本节是对交付 `28d6b5e86ebe5e704ed6a6a84923b8e07455a0e3` 的普通追加修复，原交付与上文
证据均保留；初审原件 `/tmp/review-visual-hud-20261129-edbe86fe` 全程只读。
本次起点仍为该精确 SHA、原作者分支 clean，不 rebase、不合 main、不改其它视觉线。
新证据根目录 `/tmp/visual-hud-r12-20261129-ccd4b2b3`。

### 机械复现与唯一测试输入更正

先在 clean 原 SHA 复制初审输入原字节，记录 `original-index.json`；仅对运行副本重新绑定工作区、
私有依赖和输出路径，初审 34 探针的输入/断言没有改动。`baseline-34.log` 复现 30 通过、4 红：
同席旧回合是 HUD-R1 可见问题；另一席、null view 和跨局 RefereeView 是三项辅助防御边界，
没有将它们称为额外三项产品缺陷。

初审原 Chrome 脚本也机械重跑：`baseline-browser-1.log` 中真实 useHud/ArenaTable 显示
画面第 1 回合、live 第 4 回合、seq9、12000ms 和闹钟 12；`baseline-browser-0.log`
保留英文 `model-` + 300 个 Z 在 time850 的来源段落 client880/scroll3744 与 visible 溢出。
全部初审原日志和作者既有历史失败未覆盖。

协调者在问题 `msg_539444d8e50b` 的回复 `msg_42ff4e8fd0f6` 明确批准唯一旧测试输入更正：
`use-hud.test.tsx` 的新回合子步骤从 live.turn_id=2 / view仍第1回合，改为 live.turn_id=4，
view 使用真实 `hudView(timeline,10798)` 的第4回合/席0。原 120000 和全部其它断言逐行一致，
`approved-input.diff` 与 `audit-inputs.py` 机械验证只改这一处输入，禁止其它原测试改写。

原输入文件保留于 `original/use-hud.test.tsx`。修复前原用例通过，修复后未更正的旧输入在
`original-clock-after-fix.log` 中仍按原 120000 断言失败，8 通过/1 红；没有宣称旧前提转绿。
新增仓内回归明确验证旧第1回合 timer=null/--，切到 evaluate 得到的真实第4回合/席0后
才显示120000，并断言画面 turn_id、seat、status 与 live 一致。
另将相同新增回归放到初始已完整复制、源码字节等于原28d6b5e的私有镜像执行，
`baseline-source-new-counterexamples.log` 保留7红/1绿：其中同席旧画面确实错误获得120000，
随后该相同回归在修复源码和完整515套件中通过。`baseline-source-proof.json` 绑定原源码hash；
这不是切换或改写当前分支，也没有重写初审探针。

### 修复行为与范围

HUD-R1：保留原预算单调锚定和暂停/停止/error/断联/回放及卸载行为，在返回 timer 前逐次验证
当前 overlay 的 PLAYING/SUSPENDED 状态、非空 turn_id/活动seat，与 live 当前回合/席匹配，
并核对 timeline.game_id 和 RefereeView.game_id。SUSPENDED 旧画面遇到已恢复 running 时隐藏。
返回值还检查当前预算 key，避免同一次 render 暴露上个 key 的旧 timer。
可见 cue 落后时只隐藏展示，当前 live 预算锚点继续保留；画面追上不会凭空恢复未扣除的秒数。
没有要求 event_seq==live.seq；同回合只读工具等增加 seq 后的新预算仍正常锚定。

HUD-R2：来源行拆为可收缩/单行省略的完整名称盒及不可收缩的独立牌型盒，行高固定30逻辑像素。
完整名称仍保留在可访问文本和 title 中，牌型始终可见，飞牌落点不再由名称长度决定。
新测试使用连续英文和连续中文；真实 Chrome 另直接测来源局部 bounds、scroll、牌型盒，
并逐张检测飞牌与三席手牌有无相交，不再用 page.scrollWidth 代替局部溢出验证。

本次产品源码仅 `arena/use-hud.ts`、`overlay/MoveDisplay.tsx` 和 `overlay/cards.css`；
另新增两份本线回归、上述一处获批旧测试输入和本报告。ArenaTable、正式页面、冻结协议、
StageState、timeline、shared、后端、牌面映射、正式比分与其它视觉线均没有追加修改。

### 本次验证

全部编译/测试/构建串行执行，maxWorkers=2，没有放宽 projection compiler 原60000ms/65000ms时限，
也没有修改其它原测试。新增10项分为R1的8项和R2的2项；原505仅上述获批一处输入更正。

| 日志                           | 结果                         | exit |      秒 | 输出SHA256                                                         |
| ------------------------------ | ---------------------------- | ---: | ------: | ------------------------------------------------------------------ |
| `full-515.log`                 | 49 文件，原505+新增10        |    0 | 22.2523 | `30708e08fbb5bbffe6c0c86228e0820e1ed177b2c7c6590174467511f7feaa58` |
| `repaired-34.log`              | 初审34探针原断言全通过       |    0 |  1.1360 | `60de956bcf9ed46da205f919318e40d695c0aee03911cf067d36221b2699838e` |
| `typecheck.log`                | 真实tsc                      |    0 |  2.2989 | `2551f2fc7ae9cd2c1bd4957ea21dd4a245e86e6cd099ae07f6426d4e40793c04` |
| `build.log`                    | 真实tsc+Vite，独占dist       |    0 |  4.3830 | `68a04584083861dab04d55b16f8a5f30a780a1faf98df8167c39600e278ada76` |
| `gen-check.log`                | 原三生成物--check            |    0 |  0.9233 | `7f49f155eccd67dc7c0cc2426e595f858dfc3384f6f37e4bb5e8e8c7c6acaae5` |
| `gen-private.log`              | 私有生成副本逐字节一致       |    0 |  0.4838 | `492ef6bf1a7b8f72ea073a4d0c7d10ba2cd2b5447b123b1cac09a1576e1a82a1` |
| `source-arena.log`             | 原arena范围43文件零发现      |    0 |  0.2489 | `89ad8b487e0d3f413e549799a2b062b7435fb52a778e9e79c0989c3292da1b9e` |
| `source-owned.log`             | 本线23文件零发现             |    0 |  0.2120 | `307a105e72b9f5245e1ce973eab42303e4d24f8b80eecbc4839324b5522b3e9c` |
| `fixed-original-browser-0.log` | 原浏览器20状态/原输入与检查  |    0 | 25.8532 | `c4b7e0d17c4f8cfd24c54e2c31097e745ce6af2f3eaaa3995f5464fb87e9eea4` |
| `fixed-targeted-0.log`         | 真实hook与4组局部几何/无碰撞 |    0 | 11.5628 | `b531615a4c1dfd41dc91dc819c298d199b56109a43159cbfa66fa9b30181d89f` |
| `diff-check.log`               | 无空白错误                   |    0 |  0.2385 | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` |

新失败仅包括原34反例、原不对齐输入修复后仍失败、原错误12秒见证等待超时，以及新回归文件初稿
的3条超88字符长行；全部原输出保留，修复长行后原规则零发现，零豁免。
原scene的synthetic rejected asset预期输出及Vite既有大bundle提示保留，没有改警告阈值。

真实Chrome输出在 `fixed-targeted/records.json`：原同席旧回合timer=null/--，真实第4回合12秒，
e8 overlay在live seq10时正确显示7000ms；暂停后7000ms冻结，恢复及画面追赶保持单调锚定。
断联冻结状态下，往返seek与重挂载DOM/PNG完全相同，卸载后注入clock无待执行帧。

| 局部测量（time850）      | 1920            | 1024            |
| ------------------------ | --------------- | --------------- |
| 来源逻辑client/scroll    | 880 / 880       | 880 / 880       |
| 变换后来源bounds x       | 624.5–1295.5    | 333.067–690.933 |
| 变换后来源高度           | 22.875          | 12.200          |
| 变换后飞牌y范围          | 829.333–890.333 | 442.311–474.844 |
| 名称overflow/white-space | hidden / nowrap | hidden / nowrap |
| 与三席实际手牌纸牌相交   | false           | false           |

英文306字符和中文720字符两组均满足上述局部数据；牌型自身client/scroll为57/57，
始终完整可见。名称完整text/title保留，名称盒右缘不越过牌型盒左缘；来源行高度、飞牌top/bottom
与短名A逐项比较相同。该结论直接来自局部测量与相交检测，并非页面没有横滚的推断。

已实际打开实看 `lagged-old-turn.png`、`matched-turn.png`、`bounded-english-1920.png`
和 `bounded-chinese-1024.png`；其余跨宽度对应几何记录与PNG也保留。原20状态浏览器再次通过
正反seek/重挂载，生产Dealt缺口原样重现。没有把当前旧scene截图当其它视觉线验收。

私有依赖沿用本作者工作区的完整独占副本，额外probe镜像亦完整复制；无外部依赖symlink，
没有借主仓/审查者/其它作者node_modules。Python另完整复制venv与base解释器/标准库，
Mach-O动态库及签名只在新私有副本重绑定，所有生成检查使用独占PYTHONHOME和UV环境，
UV_NO_SYNC/UV_OFFLINE/PYTHONDONTWRITEBYTECODE均开启，editable和PYTHONPATH指向本src。
HOME/TMP/cache/Chrome profile/构建目录均独占；旧初审目录只读，新截图/日志不覆盖旧证据。
保护指纹覆盖主仓及review/audio/mascots的依赖、editable和dist，比较时只排除其自然易变cache/
pycache；不推断其它作者WIP没有自然变化。最终比较记录于 `protection-comparison.json`。
本次只有自有8576 Vite，所有实例都SIGTERM并wait回收，Chrome context全部关闭。
8427/PID7471、T31、旧演示终端、真实服务、数据库、ledger、manifest、.env均未操作。

原 hook-browser 是等待错误12秒出现的缺陷见证脚本，其输入/等待断言也保持原样。
修复后它在原30000ms等待处超时，保留为 `fixed-original-witness-0.log`；这不被改写为绿。
另存同一原输入的正向 Chrome 接线检查，明确验证旧画面为 --、匹配回合才出现预算，
以及同回合新seq、暂停、seek与重挂载。

### HUD-R3 仍未解决

默认正式局没有可见 Dealt overlay/after-pause 是独立产品缺口，本次不修复。
原11ms fixture 只能证明既有显式区间的展开能力，不代表默认生产可见发牌已验收。
本次复跑生产原输入的 t=0/1/500/1000/1637/1638 仍全为 data-deal-progress=1。
协调者已另行安排 Arena 新局 opt-in 沿既有 insert_pause after-Dealt 的补卡；
其后端、时间轴、总时长及接线均不属于本次提交，也未声称已接通。

## HUD-R4 回放预算退款修复追加

本次起点为 clean `c682212daca8459640bba6e65d58ddf92c244c90`，仍是原作者分支的普通追加，
不 rebase。R1/R2 已由独立复验明确关闭；本节只修既有 R4，作者完成后待原审复验。
新证据根目录 `/tmp/visual-hud-r4-20261129-8d38723c`，初审及两次作者历史证据均只读保留。

先完整读取原复验 review/receipt、7项邻界探针及Chrome输入和记录，保存原件与原hash。
在 clean c682212 上仅重绑运行路径机械复跑：`baseline-seven.log` 为5过2红，
直接模式往返和真实 `ArenaPlayback.toggle()/follow()` 均10000→12000。
原Chrome脚本 `baseline-browser.log` exit0只是采样完成，31项中30绿/1红；
同seq10/budget7000的4000→7000及max12000→7000均复现，没有把采样exit0称为全绿。

### 修复形状与边界

将权威输入可用性 `available` 与画面可见性 `visible` 分开：回放仍隐藏timer，并令running=false、
取消自有读秒调度，但不因进入replay而清空仍有效的当前权威预算锚点。
沿用原nextAnchor，在模式切换时冻结已经扣除的余量、保留max；相同game/turn/seq/budget返回live
恢复这份余量，不重新发放time_left_ms。回放期间不扣后台时间，不猜新的墙钟deadline。
真正新game/turn/seq或权威budget变化仍走原刷新逻辑；预算/当前局/timeline身份无效时仍清空。
始终只有一个当前Anchor引用，没有按历史game保存Map或增加长期缓存。

本次产品源码仅改 `arena/use-hud.ts` 的4处判定/依赖行；R1/R2已审展示和判断逻辑不改。
新增 `arena/use-hud-replay.test.tsx` 与本报告，原515项所有文件和断言逐字节不动，
没有再次更正输入。playback.ts、正式页面、overlay、后端、StageState/shared/wire、生成物、锁均不改。

新增14项使用真实ArenaPlayback：初始同预算两次toggle/follow不退款且max不重置；
在当前11598ms原位seek，以及10798/0/1800的不同时间seek后follow；
7000预算消耗到4000后的往返保留max12000；
回放期间新seq/budget/turn/game合法刷新；空budget/空或错误timeline/错误Referee不复现旧timer。
每次回放均检查无待执行帧，返回及卸载检查单一调度和取消。原34与原7邻界保持原输入/断言。

### R4 本轮验证

每条实际argv/cwd/UTC/exit/elapsed/hash均保留于新目录commands.jsonl；
最后一轮另记录源文件运行前后hash，最终提交绑定写入receipt.json。
失败不覆盖，原projection的60000/65000ms时限和断言逐字节保留。

| 检查               | 本轮结果与日志                                                                      |
| ------------------ | ----------------------------------------------------------------------------------- |
| 全前端             | 515既有+14新增，50文件529项通过；`full-529-final.log`                               |
| 原独立探针         | 原34项通过 `original-34.log`；原7项修前5过2红、修后7过 `repaired-seven.log`         |
| 类型与构建         | typecheck、build通过，产物仅在本轮私有dist                                          |
| 生成物             | gen check与私有输出均通过，三份文件基线/当前/新生成字节一致，`generated-proof.json` |
| 源码规则           | arena 44文件、HUD自有24文件均零问题，无规则豁免；400/40/5/88、无三元及显式any       |
| 报告与差异         | 锁定Prettier 3.10.1格式/检查及git diff检查通过                                      |
| 原Chrome正向验收   | 原输入/断言仅重绑路径，31/31通过，`fixed-browser/browser-positive-records.json`     |
| 真实播放控制Chrome | 8条记录、零页面异常/写请求，`actual-playback-final/records.json`                    |

首次新增测试有两行89字符及非空Clip元组类型错误，分别保留 `source-initial.log`、
`typecheck.log` 红日志；仅修新增fixture的排版和非空类型构造，未改任何旧测试。
原复验receipt机械严格hash核验的失败也保留：其commands.jsonl在receipt快照后仅追加一条
receipt-create记录，前30行仍精确匹配原hash；其余363份文件及当前31条命令输出hash全部吻合，
详情为 `original-receipt-audit.json`，没有编辑原receipt或把该严格检查声称转绿。

原Chrome脚本修后31/31绿，原R4数据现在4000→4000、max仍12000；
R1旧回合隐藏、同回合新seq、暂停/断联/恢复、R2两种长名的1920/1024局部精确几何与无手牌碰撞、
正反seek和重挂载全部随原脚本重跑。原“等错误12秒出现”的历史反证仍保留红，不冒称已转绿。

另在真实Chrome用useSyncExternalStore订阅真实ArenaPlayback、真实useHud→ArenaTable接线：
两次真实toggle/follow分别保持10000和9000；刷新7000并消耗到4000后，真实follow与四种seek/follow
均保持4000/max12000。回放停调度，冻结态往返seek及ArenaTable重挂载DOM/PNG完全相同，卸载无请求。
已实看原退款7秒、新保留4秒和真实播放控制恢复4秒截图，均为自有8587离线fixture，不是生产页面挂载。

本轮截图包括 `baseline-browser/screenshots/replay-return-refund-1920.png` 原红、
`fixed-browser/screenshots/replay-return-refund-1920.png` 修后及
`actual-playback-final/actual-follow-preserved-4000.png` 真实follow。
原脚本seek/重挂载PNG同hash为22bfc3e3…e4，真实播放控制同hash为1591192c…b8；
各自JSON记录完整SHA256。实看新1920连续英文与1024中文长名截图，来源省略、牌型可读，
验收依据局部name/row/flight/card盒、固定飞牌位置及零手牌碰撞，不借全页无横滚替代。

依赖沿用作者完整私有node_modules副本；探针镜像和Python解释器/stdlib/环境另做完整物理副本，
不借main、审查者或其它视觉线的依赖。HOME/TMP/cache/Chrome profile独占本轮目录，
所有编译/测试/浏览器串行，测试最多2 worker；未uv sync、未写受管环境。
自有8587 Vite均SIGTERM并wait（exit143）且浏览器context关闭；未碰8427演示、真实API/费用/凭证。
`protection-comparison.json` 显示main/review/audio/mascots的依赖、dist、venv和原审证据
前后hash/size/inode/nlink全部一致：24013/13819/13819/13822/1171项均零增删改。
保护比较沿用约定排除自然变化的cache/.vite/pycache；原9份输入副本hash及49份旧测试字节复核全通过。

R3默认生产可见Dealt仍由独立事项70处理，本轮没有修复或验收其生产接线；
11ms fixture继续只代表已有显式区间能力。R4作者修复不等于整个计时/HUD已获架构终审或已上线。

## 事项64 串行合入与审查闭环追加

原始批准对象为 `f5df7064dee54479ba5d64786f109a4fb7019ce0` 的整卡26路径；
Gemini `msg_c83328f75e51` 为只读整卡源码终审通过，不冒称架构亲跑门禁。
三轮独立审查的原件分别在 `/tmp/review-visual-hud-20261129-edbe86fe`、
`/tmp/review-visual-hud-r12-20261129-edbe86fe`、
`/tmp/review-visual-hud-r4-20261129-edbe86fe`。
R1/R2于c682212独立关闭，R4于f5df706独立关闭；本轮完整核验最新独立receipt的376项文件hash，
以及命令、真实Chrome检查与精确PNG归属，未把旧报告“待复验”历史段落改写成当时已通过。

事项70真实ff-only完成并明确释放后，协调者以 `ctx_d14c51fbd7e3` 单独授予本轮唯一main、
本报告末尾及PROGRESS唯一事实行写权。亲核初始main为clean
`7d11dc0f3c4f6ec5ddceb915435d1ca7437d7594`、tree
`1e5edc9a5bbe7adb0b7062447f53c8f5115a7c17`，作者为clean f5df706。
正常rebase原28d→c682→f5df三笔到该main，得到1fe659e→fb2e422→7c74cb1；
range-diff逐笔均等价、无冲突，25批准代码/测试/fixture mode/blob逐项仍全等f5df706。
不amend/reset/squash，不夹带旧几何角色提交。

本轮在追加文档前亲跑组合分支全前端620项通过，数量为现main557+本卡63，
不是沿用旧分支529作组合总数。最终普通文档提交还要作为精确候选重跑同套分支门禁，
真实main仅允许ff-only该完整SHA，随后在实际main亲跑相同门禁；
最终完整SHA/tree、真实argv/stdout/exit/elapsed、双侧门禁和双clean均以仓外
`/tmp/visual-hud-main-ctx_d14c51fbd7e3/receipt.md` 与 `receipt.json` 记录实际结果。
本追加写入时main仍为授权7d11；不提前虚报尚未发生的main检查或合入结果。

本轮仅文末追加和唯一PROGRESS事实行，旧f5df报告完整字节前缀及旧进度完整前缀保留。
whole报告锁内Prettier3.10.1须通过；PROGRESS整篇基线/tip既有格式红单列保存，
仅新行配标准表头在独占仓外片段check0、file-info ignored=false，不格式化历史。
事项66的28音频blob及其报告、事项70的4批准blob、其余main tracked、三生成物与旧dist均保护。
依赖与Python framework/解释器/venv为本轮完整私有副本，真实loaded-image与两侧src绑定留证；
HOME/TMP/cache独占，UV_NO_SYNC/OFFLINE，无install/sync/editable写回。
沿已批准精确fs mkdir/mkdtemp缓存前缀重定向保护main硬编码.cache；真实tsc命令与原
30000/60000/65000ms时限和所有断言保持，编译/测试/build串行、最多2 worker。

四角消费契约与25blob未变，本轮诚实复用独立真实Chrome R1/R2/R4、137overlay花色恢复、
正反seek与重挂载精确PNG；复用核验与冻结对照在 `independent-reuse.json`，不冒称本轮重拍或重跑GUI。
唯一获批旧useHud输入修订、原未对齐输入红、错误12秒见证30秒红、初审/作者历史失败，
以及旧receipt命令日志快照后追加的明确例外全部保留，不把有例外的旧manifest称为严格全绿。

R3的opt-in代码由事项70合入，默认0关闭；正式manifest1800、useHud/音频数据透传和联合生产验收
仍由事项71单独实施。本轮不改ArenaPage/ArenaStageView/playback、不挂上层入口或操作演示manifest。
StageOverlay纯显示源码会随新构建生效，旧运行演示未切换，不能声称生产新效果已经上线。
无真实API/费用/凭证、push/PR/helper、8427/PID7471/T31或他人cleanup；完成回执明确归还
唯一main、本报告与PROGRESS行写权，不转授65/68/71或自动接后续。
