# 事项 61：极简 Arena 中文首页（前端独立交付）

**当前为 df7d2b2 后正常追加修复，待原独立审定向复验。**
下文首轮430绿记录原样保留；它未覆盖独立审发现的F1–F5，不能据此授代码Done。
本轮修复、原反例结果和完全隔离的新证据见末尾「F1–F5 追加修复」。

基线：`ffab94a4a8523c9462ea6286d18d8fe573cf9761`。
分支：`guoxiang/arena-simple-frontend`，本机独立工作树。
本报告与源码一同普通提交；提交 SHA、clean 回执和源码清单见
`/tmp/arena-frontend-61/final-status.json`、`source-manifest.json`。

## 完成范围

- `/` 改为极简中文首页，`/director`、`/stage` 保持原页面；原路由测试零改动。
- 左侧 16:9 牌桌复用 `SceneBackground`、`StageOverlay` 与公开 `evaluate`，
  展示三席完整手牌、动作、字幕、正式比分；WebGL 不可用时保留 2D 牌桌与全部手牌。
- 右侧提供三席 DeepSeek/greedy/random、默认 DeepSeek 地主加双 greedy、
  混合/全 DeepSeek 预设、明确的开始/暂停/继续/停止、思考秒表、最近出牌、调用和费用。
- 五个镜头及自动镜头、画面暂停、0.5/1/2/4 倍率、手动 seek 回放及返回直播。
  「暂停画面」只控制演出；「暂停对局」才写服务接口；手停显示「已手动停止」。
- 主导航在服务返回 `active_game_id` 后提供「本局大屏」；专业导演台与专业舞台单独保留。
  大屏为批准的 `/?arena=stage&game=<id>`，仅同源 GET live，无控件、导航或 POST。

## 契约与隔离

已完整阅读原 `arena-wire-proposal.md`、precise-supplement、live-semantics、
symbol-corrections，以及 `gemini-arena-readonly-stage-ruling.md`。
原稿的 `state.next_seat` 已按最后修订替换为顶层 `thinking_seat`，未扩展共享类型。
专业舞台接入缺口经 ask 后采用 Gemini 明确批准的 B 方案，无后端广播依赖。

客户端只构造相对 `/api/arena/*` 路径，所有写请求使用 JSON 与
`X-Arena-Request: 1`；无地址/key/token 输入、秘密存储、URL 凭据、SDK 或模型直连。
game ID 严格匹配 `/^[\w-]+$/` 后编码，缺失、重复或非法大屏 ID 不发请求。
型号原样来自服务 `model_id`，费用 `null` 显示「未知」，Decimal 科学计数字符串保持精度。
单局与全服务硬上限、预留与总费用只读展示。

轮询逐请求串行，成功间隔 500ms，失败指数退避至 8s，读请求 10s 超时。
旧请求以 AbortSignal 加 generation 隔离；卸载取消请求和时钟。
每轮更新 status/calls/cost/error；时间轴按 game/seq/rev 接受与重新校验。
相同 rev 的新 seq 不丢失，同 tuple 保留已接受 Timeline 的对象身份。
拒绝 seq/rev 回退、历史前缀改写与已持久化叠层事实矛盾，失败保持上一张可信画面。
已选局不会因其他会话开始新局而跳转；需要显式「观看当前进行中的对局」。
直播从最新已提交片段开始播放真实 show 区间，不延长事实尾时间。
思考秒表仅消费顶层 thinking_seat/running，与演出时钟分开。
手动 seek 进入回放，后续事实保留回放位置；终局/手停不自动重开。

## 验证结果

所有命令的完整 argv、cwd、exit、耗时、日志路径和 SHA256 存于
[/tmp/arena-frontend-61/commands.jsonl](/tmp/arena-frontend-61/commands.jsonl)。
最终源码范围为新增 `web/src/arena/**`、唯一报告和 `routes/App.tsx`；
无 director/stage/timeline/shared/后端/锁/中央文件修改，无豁免、显式 any 或依赖升级。

| 检查                                                                  | 结果                              |                     秒 | 日志 SHA256                                                        |
| --------------------------------------------------------------------- | --------------------------------- | ---------------------: | ------------------------------------------------------------------ |
| 原测试：`npm test -- --run --exclude 'src/arena/**'`                  | 374/374，exit0                    |                16.0838 | `eea615172c27db22b61afc915f62ee66e4f8eaaeaf3bc6e156f535d821991de4` |
| 最终全量：`npm test -- --run`                                         | 原374 + 新56 = 430/430，exit0     |                18.8324 | `a7a84fab3a6f14aa6475fa20d531e5ade0ab356a171729f7df028aef7a3137a6` |
| 最终 `npm run typecheck`                                              | exit0                             | 见总账 typecheck-final | 见对应日志总账                                                     |
| `npm run build -- --outDir /tmp/arena-frontend-61/dist --emptyOutDir` | exit0，含 typecheck               |                 4.5885 | `7abd2f043a091355f8a40b343419b2b902422533ab03f7834aceaad37ce6ccb6` |
| `npm run gen:types -- --check`                                        | 三产物无改动，exit0               |                 0.6861 | `595558b72caba6bd2fca1705b5ac53dfcbe63f4632528e9ed98a8e80d9768958` |
| `npm run gen:types -- --out-dir /tmp/arena-frontend-61/generated`     | 临时重生，exit0                   |                 0.6029 | `43a27e58d272fc2bebd29d8d14fb9f204211ef21ec4ae60e7a17b0f3b72bb6d3` |
| 新源码 TS AST/行宽检查                                                | 29 TS/TSX/CSS 文件，零发现，exit0 |                 0.2354 | `56e51fa095d4fbd59bded074d4e6484e257cc988d05425109f21a6ef7663cc7b` |
| `uv run pytest tests/test_code_rules.py tests/test_layering.py -q`    | 原42项通过，exit0                 |                 3.0032 | `45e00f2cc162072e381af0198bc09a54daa73544fa9cd47b4ed25760a061c4aa` |
| 隔离 Chrome headless 浏览器                                           | 几何、控件、只读与回退通过，exit0 |                19.2285 | `e31c786bba2cfd9cc119b93fd75193765d75db1d45481079e0242af118f38ffb` |

代码检查采用原 T32 的生产函数 ≤40 行、文件 <400 行、88 列、零三目/显式 any
检查方式，并加参数 ≤5；测试文件也检查行宽、文件长度、三目与显式 any。
未修改原检查器或阈值。所有生产文件与新测试各文件均 <400 行。
原 scene 测试的 `SecurityError: synthetic rejected asset` 是既有故障注入输出，全部仍通过。
构建保留既有大 chunk 提示（约 1.41MB），未降低警告阈值。

三产物基线/当前/临时重生哈希完全一致，完整对照见
[generated-byteproof.json](/tmp/arena-frontend-61/generated-byteproof.json)：

- `types.ts`：`6171639d9a2cc140d22a89acd9b3a36fa1051d21aaf04eacae5456f30bb3ee95`
- `contract-samples.ts`：`53a7ab0bf7230f3096f9f2a872490ec97d5aa8c2d671bcddf437d2251012c45c`
- `contracts.schema.json`：`bca399751e3ab929a661702769322def8b3cafbd7de658e88abbc262c738d7ae`

## 真实浏览器实看与旧失败

Chrome 使用本机现有二进制、独立临时 profile/context、headless + SwiftShader，
未复用用户 Chrome。另在本工作树新建 Orca 临时页面检查真实无后端空态，console 零条目。
测试服务仅监听 `127.0.0.1:58461`，所有构建输出在 `/tmp`，未写工作树或 main 的 dist。

1440×900：牌桌 933.33×524.98；完整 54 张手牌在框内，普通牌点约18.47 CSS像素；
右侧信息下沿822.38，画面控制下沿878.98。
1024×768：牌桌690×388.125；完整54张手牌在框内，普通牌点约13.66 CSS像素；
右侧信息下沿763.38，画面控制下沿723.13，均无横向溢出。
大屏无 button/input/select/link/nav；测试收到的 live 全为 GET；
五镜头、画面暂停与服务暂停区分、同 rev 新 seq、手停保留画面均实测。

实看截图（均已人工查看；有牌画面全部使用明确标注的 test-only fakeAPI）：

- [1440 桌面](/tmp/arena-frontend-61/final-browser/fakeapi-home-1440.png)
- [1024 首屏](/tmp/arena-frontend-61/final-browser/fakeapi-home-1024.png)
- [只读大屏](/tmp/arena-frontend-61/final-browser/fakeapi-stage-1440.png)
- [WebGL 不可用回退](/tmp/arena-frontend-61/final-browser/fakeapi-fallback-1024.png)
- [真实无后端空态（Orca）](/tmp/arena-frontend-61/final-browser/native-unavailable-1024.png)

截图 SHA256 见 [screenshots-sha256.json](/tmp/arena-frontend-61/screenshots-sha256.json)，
完整请求/几何记录与可复跑脚本见 `final-browser/browser-checks.json` 与 `browser.mjs`。
浏览器数据记录明确写入 `fakeAPI: true`、`realDeepSeekTested: false`。

旧失败日志保留，未覆盖：`arena-tests-initial.log`（50过5败；时钟捕获真实 timer、
测试 API 创建后未更新状态，均已修复），`source-initial.log`/`source-second.log`
（拆组件/样式并收紧行宽修复），`browser-layout.log`/`browser-layout-diagnostic.log`
（首屏控制下沿超出，现以明确几何断言通过）。最初无竖直下沿断言的原始截图保留于
`/tmp/arena-frontend-61/fakeapi-home-1440.png` 和 `fakeapi-home-1024.png`，不冒称最终截图。
账本建立前两次类型错误的工具转录另存 `early-typecheck-transcript.txt`，耗时未知，未补造。

本 worker 的预览 PID53451 已 SIGINT 收尾，临时 Orca 页已关闭、Chrome已退出；
`own-server-stopped.log` 确认本工作树无监听端口。用户8427/PID22916与T31预览未停止、
刷新或修改；PID22916启动时刻仍为2026-11-29 11:13:45。

## 待后续独立审与集成

本交付完成可测 UI 和服务契约客户端，不宣称真实 DeepSeek 已连接或真实整局已验。
未读真实 key/env、未发付费请求、未在产品里加入假局或 fixture 开关。
后端就绪后由协调者另做受控真实集成、独立实测与架构终审；本线无 main 租约，
未 merge/push/PR，未派 helper，未执行工作区 cleanup。

## F1–F5 追加修复（父提交 df7d2b2，待原审定向复验）

新证据独占目录为 `/tmp/arena-frontend-fix-df7d2b2-20261129-144259`，以下简称 `FIX`。
原作者 `/tmp/arena-frontend-61` 与原独立审
`/tmp/arena-frontend-independent-df7d2b2-20261129-142246` 的日志、输入、截图和断言未覆盖。
已完整阅读原独立报告、公开前缀生成器、8项探针、浏览器与首屏断言脚本。
本轮未改 App、原430项测试、stage/director/timeline/shared/后端/锁/中央文件。

### 五项修复及必要边界

**F1：记录已呈现的动作/字幕进度。** 新 `LiveProgress` 接续尚未呈现的已提交片段，
不再每批跳最高event_seq。返回直播同样优先处理新到的未呈现出牌；用户主动seek离开
当前已开始的动作时，不把该动作再加入直播，后续新到动作仍保留。
积压时仅调整直播的播放推进速度，帧边界不能越过未呈现的动作/字幕起点；
不改任何Timeline时间、片段、手牌、事实尾或裁判规则，画面仍由原evaluate生成。
重复返回直播不会反复播已呈现动作，回放暂停/倍率仍独立于真实服务。

原公开 seq2→seq5、每50ms采样的F1探针通过。额外使用同一公开Bot完整174事件前缀：
从seq2一次追加到终局，41个有出牌动画的事件及57个字幕事件均被采到，
106100ms事实尾在虚拟10800ms追上；12秒上限未修改，没有丢事实修绿。
明细为 `FIX/full-catchup-50ms.json`；原df7d2b2播放器作为负面对照仍漏掉e4动画和字幕。

**F2：区分事实payload与可变的展示投影。** rev增加允许同刻合并消除中间overlay，
同rev仍拒绝已知正时长投影缺失；共同event_seq的手牌/牌权payload必须一致。
同seq的公开state手牌、轮次、牌权、底牌、history、座次和结果仍逐字段核对。
每个首页/大屏实例自有 `ArenaFacts` 还保留已知overlay事实payload，
即使rev2中合并消失，rev3恢复时也不能改坏；没有对所有rev变化一律跳过校验。

原公开 `apply_overrides` 的rev1→零思考rev2→恢复rev3原输入全部接受。
坏共同牌权、同seq手牌/轮次/history改写，以及合并消失后损坏恢复的负面对照均拒绝。
仓内 `fixtures/zero-think.json` 仅供测试，来自该公开生成器三代原输出，生产入口不导入。
新Python运行重新生成的195份响应（192基础前缀+3代覆盖）与原JSON逐字节相同，SHA256：
`85501d4c796f49bfbcae2aae6d8fb61893e41da6f5aabfc8b3eee5ff90756263`。

**F3：POST等待最多10秒。** `writeDeadline` 独立结束本地等待并abort，
即使运输层忽略Abort也释放busy并恢复GET核对；迟到resolve/reject不会再套用写入状态。
未确认的写操作保留「结果不确定」提示；未知创建结果还阻止重复开局，并提供可用的「核对操作结果」只读入口，
GET确认新活动局后解除该保护。对已存在的局，真实可用控制在GET核对后恢复。
所有分支只发一次POST，无自动重发；卸载释放截止计时器与监听器。
原120秒悬挂探针转绿，新回归验证9999/10000ms边界、晚到成功、卸载取消及暂停超时后
停止/暂停控件恢复。没有把客户端abort声称为已取消服务端计费。

**F4：error仍占用准入。** `canStart` 对running/paused/error均禁开新局；
同一活动局error允许明确stop，等待后端响应确认释放，未乐观伪造stopped/finished。
原错误态探针与仓内延迟确认用例通过；公开响应字段/路径未变化，后端R2仍属后端卡。

**F5：错误和费用优先进入首屏。** 会话信息先显示连接、错误原因和费用，
错误时省去重复的等待思考/最近出牌摘要；左侧完整牌面与出牌叠层不变。
未截断英文错误、未滚动页面制造通过，也没有隐藏核心控制或费用。
1440和1024分别实测费用阻断与执行error共四张截图，均已人工实看。
1024：错误框y591→644.1875、正文最下沿632.59375、费用下沿735.5625，
开始按钮下沿374、暂停/继续/停止下沿489；54牌在690×388.125牌桌内，无横向溢出。
1440费用阻断：错误下沿699.1875、费用790.5625，均在900高首屏内。

### 原浏览器断言的精确处理

协调者对ask `msg_c6d5e9c7d464` 的答复明确批准纠正这一验收预期：
原browser.mjs第120行在返回直播后立即要求slider≥1800，正是跳过e4的旧行为。
原脚本字节与原断言均保留，并针对最终新源码真实执行：
`browser-original-current.log` **exit1，唯一实际失败位置为120:9**，标记为
「旧行为断言不再成立」，没有宣称原整份脚本通过，也未计入未执行的后续步骤。

衍生 `browser-fixed-current.mjs` 只在该处改为50ms实际DOM画面采样，
要求e4出牌和“三”字幕真实出现、手牌逐帧匹配公开时间轴、有限时间追到2600尾端；
保留原合批事实、原2×选择、原时间戳与其余输入。该完整脚本exit0，e4约800开始，
1000/1191采到“三”，1008ms墙钟追到尾端。后续手动字幕几何、五镜头、
画面/服务暂停分域、只读大屏、非法ID/404、手停、卸载与WebGL回退均继续执行并通过。
`browser-current-minimal.diff` 另含为保留旧输出而改的新证据/独占profile路径，属于机械隔离。

额外 `capture-live.mjs` 使用CDP原始合成帧捕获，仍为seq2→seq5、原2×，
没有seek到字幕或暂停画面制造字幕；`live-composited-current/frame-006.png`（1157ms）已人工实看，确实同时显示「跟随直播」、出牌动作和“三”字幕。
Playwright普通screenshot等待导致的1269ms无字幕截图、CDP过渡帧005均保留，
未冒称这些过渡图有字幕。
带额外截图的衍生完整套件 `browser-fixed-live-proof.mjs` 也exit0，
与前一个严格50ms采样运行分开记录，截图开销未混为采样时间精度。

原首屏断言 `browser-error-first-screen.mjs` 逐字节未改，读取衍生运行实际几何数据，
重新执行exit0；输入拷贝来源在 `first-screen-input-provenance.json`，未修改几何数值。
追加四张错误图还用Range逐行验证正文边界、费用和所有核心按钮边界，见
`error-screens-current/geometry.json`。

### 本轮验证、隔离与源绑定

全部命令完整argv/cwd/exit/elapsed/输出SHA256及UV隔离环境在 `FIX/commands.jsonl`。
每个日志名称独立，不覆盖前次失败。最终关键命令如下（cwd均为FIX内mirror/web）：

| 命令/入口                                        | 结果                     |      秒 | 输出SHA256                                                         |
| ------------------------------------------------ | ------------------------ | ------: | ------------------------------------------------------------------ |
| 全前端，排除两份临时独立探针文件                 | 原430+新增13=443通过     | 15.5403 | `16833c17482d953ea2e19f3d34f6d8f4f7675e3729d51c8be20e532843333898` |
| 原8探针+额外2边界探针                            | 10通过                   |  1.8608 | `b628085186db262f4ada87cc06f1aa2ee5054933c8fc748cb7918a9091523773` |
| npm run typecheck                                | exit0                    |  2.6931 | `2551f2fc7ae9cd2c1bd4957ea21dd4a245e86e6cd099ae07f6426d4e40793c04` |
| build + typecheck，outDir仅FIX/dist-result-check | exit0，保留大chunk提示   | 11.4787 | `4ec8a3402339e8a87127c8983a565f321b067144e31b932b81a3bb40bf99bb7b` |
| gen:types -- --check                             | exit0                    |  0.8506 | `7f49f155eccd67dc7c0cc2426e595f858dfc3384f6f37e4bb5e8e8c7c6acaae5` |
| gen:types临时重生                                | exit0                    |  0.7182 | `40943ad81838922151436348126b8fb63c85c9c0168869b44bd7e1adefe12917` |
| 原生产规范/参数检查                              | 35文件零发现，exit0      |  0.2358 | `8a6c9ae5c0b9d4b14401a8fdafc67f221eabc5e91392d332c4f001ab2b2ba094` |
| 原浏览器在修复后执行                             | 旧行为断言exit1（120:9） |  9.0287 | `82a279d86bfe9a986b826e5c8c7af4e7f62a2ded9ccfca6b49c391ff1bfbc00c` |
| 修正版完整浏览器                                 | exit0                    | 17.0742 | `15488a58186f0b68f5835ab05989a8bb83b1599ad33b8d6ce4b51793376a8872` |
| 原首屏y边界断言                                  | exit0                    |  0.0608 | `8ba03f4ffec4534fe9379c98e92f5697641428aac89e738daea91e6dbc948853` |
| 1440/1024四张错误态                              | exit0                    |  9.9217 | `85a02fbfc5b8e0106d06ee3fbc9c0f7b15a5680d67829979e43a33f92bef1db1` |

源清单为 `FIX/source-manifest.json`：产品web/src逐字节等于验证镜像，
原38测试文件（430项）的Git blob与本轮文件相同，原374项亦保留。
最后仅缩短一个新增测试名称以满足88列，相关3项及原8+额外2项合计13项再次通过，
对应directed-current.log；所有断言和产品源码均未因此改变。
精确追加提交SHA、clean与证据文件哈希见FIX/final-status.json及artifact-hashes.json。
`generated-byteproof.json` 验证df7d2b2/当前/镜像/临时重生三产物完全一致，
SHA256仍为首轮列出的三个值。没有跑无关Python全仓。

Node与Python依赖均从本线自有工作树完整复制到FIX，未借用main/原审镜像依赖。
只在副本重定向editable pth；实际pkddz导入位于FIX/mirror/src，sys.prefix位于FIX/venv。
每次检查/构建设置 `UV_NO_SYNC=1 UV_OFFLINE=1`，隐式gen不会同步共享环境。
所有依赖链接（除系统Python解释器）解析在FIX之内；Vite cacheDir和.vite-temp也在FIX内。
原浏览器硬编码的Playwright工具导入通过Node钩子机械映射到完整自有副本，原脚本字节不改。
本轮没有更动主仓环境或删除原审镜像，不能把此前独立审自身隔离违例当产品缺陷。

本轮自身早期问题如实保留：源规范长描述已修正；一次npm在根目录执行找不到package.json，
未进入产品测试；准备阶段/tmp与/private/tmp规范化比较误报外链，未执行共享依赖。
额外全前缀12秒追赶初测尚差814ms到尾，日志 `public-and-catchup-probes.log`保留；
调整实际追赶策略后原上限/断言未变，最终10800ms到尾。未篡改原反例修绿。

截图入口（均为fakeAPI，未验真实DeepSeek）：

- [1024费用阻断](/tmp/arena-frontend-fix-df7d2b2-20261129-144259/error-screens-current/paused-1024.png)
- [1440执行错误](/tmp/arena-frontend-fix-df7d2b2-20261129-144259/error-screens-current/error-1440.png)
- [真正直播字幕合成帧](/tmp/arena-frontend-fix-df7d2b2-20261129-144259/live-composited-current/frame-006.png)

新HTTP测试端口动态独占，临时Chrome/profile只属本轮并均在finally关闭，
各cleanup.json与最终端口/进程证据保留。用户PID22916启动仍为11:13:45，
未停止、刷新或修改8427/T31；无main/merge/push/PR、key/付费、helper或工作区cleanup。
这仍是作者追加修复自测，待原独立审复验和架构终审；真实集成和后端R2不在本卡中冒领。

## R1追加：明确拒绝与未知创建结果分开（基线4a05e2b）

本节仅处理原复验剩余P2，不重开已关闭F1/F2/F4/F5。
独占证据目录（以下称R1FIX）：
`/tmp/arena-frontend-fix-4a05e2b-20261129-153653`。
基线为clean `4a05e2bc5b7fd4d909838016960c7e4b0b2199ab`；
最终追加SHA和clean状态见R1FIX/final-status.json。

### 最小行为修复与后端对齐边界

`ArenaError.outcome`默认`unknown`。只有实际create路径的HTTP503、媒体类型
严格为`application/json`（允许正常大小写与参数），且完整JSON是只有一个detail字段的对象、
detail精确为`Arena spending unavailable`，才标为`rejected`。
该固定白名单拒绝显示中文费用准入说明，不回显任意后台原文。
GET及pause/resume/stop不进入创建拒绝分类。
通用503/其它5xx、错误媒体类型、HTML、坏JSON、断流、网络断连、超时、
成功状态但响应解码失败，全部保留未知结果保护。

控制器在明确拒绝后不留下uncertainCreate；继续GET核对并保留固定拒绝说明，
stopped或idle允许用户调整成本地选手后显式再次开始。
只读「核对操作结果」入口在保留错误时仍可用；核对自身不发送POST。
新操作清掉旧拒绝说明；未知创建结果仍必须看到真正新active_game_id才解除原保护，
超时后的迟到拒绝/成功也不能反写当前状态。没有自动重发创建或计费请求。

ask `msg_4c17c5c7d270`、协调者答复`msg_3c6d4e0ec66b`已确认：
当前后台全局_domain_error会把费用RefereeError掩成Resource unavailable，
不能把本轮fakeAPI固定JSON冒称已有生产行为。
协调者负责在会话锁内、未建局/未launch的费用blocked准入分支做窄拒绝响应对齐；
本线不改后端、全局掩码或wire字段。
实际ASGI/浏览器双方集成必须另验这个真实拒绝分支；本轮无真实模型/key/收费调用。

### 原反例、mock前提修正与新增回归

原复验目录`/tmp/arena-frontend-rereview-4a05e2b-20261129-151642`完整保留。
原R1单元文件、原两个客户端浏览器脚本、原输入、红日志及停止旧局截图/record均逐字节核验。
原单元构造的是通用`new ArenaError('对局服务暂不可用',503)`，没有确认未建局的信息；
依照上述批准，原文件原样复跑R1一项，**exit1，仍在第38行断言失败**，其余三项明确跳过。
这条是缺少明确拒绝证据的mock前提不成立，未宣称原探针绿。
派生副本仅为这个mock增加第三参数`'rejected'`，其余输入与断言不变，R1一项exit0；
最小diff为`probe-minimal.diff`，没有改仓内原443项断言。

原真实客户端脚本`known-503-stopped-ledger.mjs`和`known-503-browser.mjs`
直接用字节一致副本执行，输出仅由import.meta所在新目录隔离，**两者原断言均exit0**。
stopped/SUSPENDED旧局、未知费用、预留0.3024576原输入确认：
明确拒绝后切三席本地并手动核对，开始按钮可用，POST仍仅一次；idle输入也通过。

新增仓内23项覆盖严格媒体/固定对象、通用503及其它5xx、坏JSON/HTML/截断响应、
断连、成功坏体、GET/控制不误分类、stopped和idle两种恢复、仅显式第二次POST、
超时后迟到明确拒绝仍锁定。原10秒/120秒、晚成功、新局GET解除、error准入与
暂停停止确认测试保持原字节并通过。全量现在为原443+23=466项、44文件。

### 亲跑证据与范围保护

完整argv/cwd/exit/elapsed/输出SHA256在R1FIX/commands.jsonl，主要结果：

| 日志                         | 结果                               |      秒 | 输出SHA256                                                         |
| ---------------------------- | ---------------------------------- | ------: | ------------------------------------------------------------------ |
| targeted.log                 | 相关29项通过                       |  3.3341 | `2674111e472169308654eabff3a9c9f00bd7d61ab18b3e93d9f10fc0fc6007ee` |
| full-466.log                 | 466/466，通过一次全前端            | 15.0259 | `830b4fb9a03dd62675bbdf1d0daddfe780a50e90b7f8c9fd2db23d96b4784a17` |
| typecheck.log                | exit0                              |  2.5705 | `2551f2fc7ae9cd2c1bd4957ea21dd4a245e86e6cd099ae07f6426d4e40793c04` |
| build.log                    | exit0，独占R1FIX/dist              |  4.2607 | `181e0316fbbbce6b1a385559a983b1a994e65edc358484893660c32c76d72ecc` |
| gen-check.log                | exit0                              |  0.4783 | `7f49f155eccd67dc7c0cc2426e595f858dfc3384f6f37e4bb5e8e8c7c6acaae5` |
| gen-temp.log                 | exit0                              |  0.6736 | `b80b70597a48210308bb12f00f110c420a851349ceccf2bd617f062a93e04b7a` |
| source-rules.log             | 37文件零发现，400/40/5/88等原口径  |  0.2428 | `eca66846e8a4ec810486e1b3d05f6a42c1364954b9a05a2be0dc6f69dacaff71` |
| original-r1.log              | 原mock前提反证exit1                |  1.2026 | `16fa12428298074870664813941d757fe60344f80df2b2d05328355cc76eeffa` |
| classified-r1.log            | 仅显式分类的派生项exit0            |  0.9687 | `6a3dedc839903e563b0c7d979a0c396f8f24f5d09c73ea4493d9836c9bc02212` |
| browser-original-stopped.log | 原客户端停止旧局输入exit0          |  6.1553 | `78b1e0e1e159079df402fd5ac47a380eae9895409c9a4d5ec87adc2acd8581d7` |
| browser-original-idle.log    | 原客户端idle输入exit0              |  3.8995 | `26b5fa0301205b4c8b4e54d2b9cb78ccb59b968799e5de9177742b09d717d8e3` |
| browser-recovery.log         | 显式本地开局及unknown重复保护exit0 | 10.3913 | `ca9ebaa3ceb692ccda31b93d216f5d596c8e411b5c2e662b5604416a079eb995` |

最小新headless在1024×768真实渲染：明确拒绝后只读核对、切三席本地、再次显式开始，
两次POST恰好对应两次点击；通用503连续GET核对后仍禁开始，等待后POST仍一次。
已实看`recovery-browser/confirmed-ready.png`、`unknown-guarded.png`与
`explicit-local-started.png`，错误/费用/核心按钮均在首屏，54张牌可见。
全部只是fakeAPI测试；不代表真实DeepSeek整局或真实费用账本已集成验收。
原F1即时跳尾红仍属上一轮历史，不重复无关已关闭GUI，也未覆盖旧日志或截图。

source-manifest.json绑定产品web/src与验证镜像字节、42个原测试文件（443项）原blob，
App/旧stage/director/shared/Timeline/后端/规则/锁/中央零改；仅arena相关六文件和本报告变更。
generated-byteproof.json核对基线/当前/镜像/临时重生三生成物完全一致，
三个SHA256仍为本报告首轮值；execution-input-hashes.json与artifact-hashes.json绑定脚本和证据。
diff检查及范围审计结果另记独占日志，最终精确提交/clean在final-status.json。

Node/Python/Playwright依赖从本线上一轮独占副本完整复制到R1FIX，无借用运行软链；
只有副本editable pth/direct_url重定向至R1FIX/mirror，实际导入/解释器前缀已核。
全部运行启用UV_NO_SYNC=1、UV_OFFLINE=1；Vite配置仅副本增加cacheDir，
build输出、后续npm/UV缓存与TMPDIR在R1FIX，未写main dist或共享依赖。
没有运行无关Python全仓，没有读取key/env或后端WIP测试，没有处理旧审隔离事故环境。
既有synthetic SecurityError与大chunk提示原样保留，均非失败。
三个动态测试端口与临时Chrome均finally收尾，process-cleanup-proof.json实际核验端口关闭。
未操作22916/8427/T31或用户浏览器，无helper/main/merge/push/PR/真实API/付费/工作区cleanup。
这是作者最小追加修复，待原独立审定向复验、架构终审及协调者双方真实分支集成。

## 独立复验与架构只读终审（精确 b319bb02；报告准备轮）

本节记录后续终审事实；前文“待复验”“待对齐”等文字保留其原提交时点含义，
不删除旧结论、失败日志、验收前提更正或隔离事故记录。
本轮仅整理唯一报告，没有重新运行前端测试、类型检查、build/gen、Python 或浏览器。
以下测试、截图和规则结论均明确复用既有独立/作者证据，不计作本轮亲跑。

### 最新独立复验归属

最新原审报告为
`/tmp/arena-frontend-rereview-b319bb0-20261129-154519/review.md`，
目标精确为 `b319bb02f20e2d791be33ba06de6ce973f774408`，
父为 `4a05e2bc5b7fd4d909838016960c7e4b0b2199ab`。
该独立审结论为 F3/R1 关闭，未发现新的可操作阻塞；F1/F2/F4/F5 此前已关闭，
本次独立审也未重复这些复杂 GUI。该报告本身不授代码 Done/main。

独立审本人亲跑全前端 466/466（44 文件，20.057 秒）、相关 29/29、
类型/构建/gen 三生成物字节校验与 37 文件源码规范检查；
本报告准备轮只复用这些结果。原 443 项所在 42 测试文件的 blob 均不变。
Python 42 项规则/分层也是按输入等价复用最初独立审结果，没有在最新复验或本轮重复全仓运行。

独立审将三类 R1 证据分别保留：原通用 ArenaError(503) mock 仍为 unknown，
R1 一项原断言在第 38 行 exit1，其余三项过滤跳过；仅补 `'rejected'` 的获批派生 mock
R1 一项 exit0，其余三项跳过；两份字节一致原客户端 stopped/idle 脚本原输入和断言均 exit0。
这些结果不相互替代，不把缺少明确拒绝证据的旧 mock 宣称为通过。
此前 F1 即时 slider≥1800 旧行为断言的红色结果及批准更正也继续保留，不补写未执行步骤通过。

独立审的 stopped/idle × 固定费用拒绝/通用 unknown 共四组原生客户端检查均通过：
固定拒绝在再次显式点击前 POST 仍为一次，点击后三席本地新局 POST 总数才为二；
通用 Resource unavailable 经连续 GET 核对与等待后仍禁开始，POST 保持一次。
独立审实际查看六张 1024 截图，错误、核对按钮、费用/预留与核心控制在首屏。
本轮只复用其 `native-four-cases.log`、`recovery-four-cases/` 与对应记录，没有重跑 GUI。

该独立审只读核对后端精确 `d1c7c3f50c87557baeda9cc734e04d776405cbb9`：
会话锁内费用 blocked 窄拒绝发生于生成 game_id、ledger/facts/launch 之前，
API 仅捕获窄信号返回固定 503 JSON，前后端消费者源码契约等价。
独立审未运行后端测试，也未据此冒领双方实际 ASGI/浏览器集成；
前文提交时“待后台对齐”仍属历史记录，实际运行集成另由协调者完成。

### 初审隔离事故及修复归属继续保留

最初独立审曾借用 main `.venv` 和作者 Node 依赖运行：
未设置 UV_NO_SYNC 的间接 gen 将 main 中 pkddz editable 映射指向独立审 `/tmp` 镜像，
Vite 临时编译另触及作者 `web/node_modules/.vite-temp` 空目录 mtime。
这是独立审执行隔离失误，不是产品缺陷；tracked clean 不能撤销这些环境写入，
首次 uv 未锁 offline 也不能补称全过程绝对无依赖解析外网流量。
原事故、原镜像与原日志继续按
`/tmp/arena-frontend-independent-df7d2b2-20261129-142246/review.md`
及其 `environment-incident.json`、`borrowed-node-cache-metadata.json` 记账。

恢复 main editable 映射由协调者离线处理，不是作者或本轮执行：
回执 `/tmp/arena-frontend-rereview-4a05e2b-20261129-151642/main-repair-receipt.json`
记录仅以 `--no-deps` 离线重装本地 editable 包，来源恢复为
`/Users/lefthand/pkddz`，当时 main 为 ffab94a4、tracked clean、无服务重启。
后续独立审使用完整自有副本并核对保护指纹，未以新 clean 掩盖初审事故。
本轮不更改、删除或“清理”任何旧审镜像、依赖环境、回执或用户服务。

### 架构终审结论与当前有限交付边界

Gemini 整卡只读终审 `msg_db6bb4900ab6`，完整归档于
`/Users/lefthand/.orca/bots/bot/gemini-arena-frontend-final-ruling.md`：
已只读通读精确 b319bb02 的 App 与全部 19 份 Arena TS/TSX 生产文件及最新独立复验报告，
批准该精确前端作为“Arena 极简中文首页与只读大屏（fakeAPI 独立闭环）”进入串行合入队列。
架构侧未亲跑测试或浏览器，其结论归属是只读源码与证据终审，不能冒称独立实测。

架构要求全部 38 个批准代码/测试/fixture 的 mode/blob 与 b319bb02 逐项相等。
本轮只准备唯一报告，不持 main 租约，不跟随 main/rebase，不写 PROGRESS，
不记录尚未发生的前端合入，不转授另一 worker 的后端 main 租约。
后端 main 若在外部前进，只在仓外回执作只读记账，不更新本分支代码。

`gemini-arena-report-format-ruling.md` 另批准仅对本卡新报告作锁内
Prettier 3.10.1 纯机械排版，并追加真实终审归属；不得删改任何旧语义、数字、命令路径、
hash、红色失败或事故归属。本轮原 b319 报告 Git blob、原件副本、原 `--check` exit1
及纯格式 diff 均独立留档，追加事实另存，不覆盖原输入或旧日志。

本轮回执与完整 argv/cwd/exit/elapsed/hash、原件/格式/追加分列 diff、语法树内容核验、
38 文件 mode/blob 及其它全部 tracked 字节保护，位于
`/tmp/arena-frontend-report-prep-b319-20261129-160113/receipt.md`
和同目录 `receipt.json`、`commands.jsonl`。
格式化后的旧报告前缀必须精确等于单独对原件运行 Prettier 的确定输出；
整篇报告 `--check` 与 `git diff --check` 是本轮亲跑文档检查，测试结果均为复用。

当前有限闭环仍是本机 fakeAPI 前端验收，不代表真实后端已联通或真实 DeepSeek 已成功。
等待后端先序整合并明确释放租约后，由协调者另授前端唯一 main 整合任务；
两线合入并释放租约后，实际同源 ASGI/浏览器联合烟验、型号可用性与
单局 $0.50 / 总计 $2.00 封顶的真实 DeepSeek 一局仍由集成项负责。
本轮没有模型/API/key/env/费用、用户 22916/8427/T31 操作、helper、push/PR 或工作区 cleanup。

## 获批串行整合轮（后端 main 32d7fec 基线）

协调者确认事项 60 已实际 ff-only 合入并明确归还租约后，
本任务 `ctx_ae7c2d0aaaf3` 才获唯一 main、前端报告及 PROGRESS 唯一行写权。
核验起始 main 为 clean `32d7fec1b9fd327f89d26862723c8ec1d73af9ef`，
tree 为 `41100e44d9226274bffde40783452dd571fc379e`；
作者起始为 clean `86e900c648c279039cd6c00753abfde7af75cad7`。
后端实际合入与释放以
`/tmp/arena-backend-approved-main-ctx_8ad636a48c24/receipt.md` 为来源，
不把前文报告准备轮的无租约事实改写成当时已经取得租约。

原 df7d2b2→4a05e2b→b319bb02→86e900c 四笔正常提交已等价 rebase 至 32d7fec，
重放后 tip 为 `4f63e9fb380220cdb092f0efb2c89cdf5d63bec6`，range-diff 四笔全为 `=`。
没有 amend/reset/squash，也未修改冻结代码解决冲突。
全部 38 个批准代码/测试/fixture mode/blob 保持精确 b319bb02，
原 App 仅根路由切 Arena；后端已合入的 26 代码/测试路径及其它基线 tracked 受保护。
本轮另以普通文档提交仅追加本节与 PROGRESS 一行，保留 32d7fec 的完整进度字节前缀。

本轮分支及实际 ff-only 合后 main 的最终完整 SHA/tree、真实 merge stdout、
两侧 466 项测试、typecheck、含 typecheck 的 build、只读 gen 三产物字节核验、
原 37 文件源码规范、锁内 Prettier 报告整篇及新增进度片段、历史整篇进度格式红、
diff/范围/依赖 editable 指纹/旧 dist/未知未跟踪清单与双侧 clean 的实际结果，
均以 `/tmp/arena-frontend-approved-main-ctx_ae7c2d0aaaf3/receipt.md`
及同目录 `receipt.json` 为准；不在合前预写尚未发生的 main 门禁成功。
回执同时明确本轮最终写权归还，不转授或自动接集成项。

两侧 build 均从对应真实源经相同 npm 构建入口执行，
仅用 `--outDir` 指向本任务独占外部目录，cache/tmp 也外置；
不是在源码镜像构建，也不替换用户演示正在读取的 `/Users/lefthand/pkddz/web/dist`。
最终 main 外置 dist 的完整 manifest、哈希及入口由回执提供，供事项 62 后续引用；
源绑定构建完成不代表旧演示页面或旧 dist 已升级。
gen 的 UV_NO_SYNC/UV_OFFLINE 与自有 Python 依赖副本阻止共享 editable 重绑，
Node 仅只读使用本地锁定依赖，实际 Vite 配置只在仓外叠加 cacheDir/root，使用 native loader。
不改锁或生产配置，不安装/同步共享依赖。

精确 b319bb02 原作者 466、独立复验 466/29、四组原生 fakeAPI/1024 截图及
此前 F1–F5/R1 浏览器边界按 38 文件等价复用，**不冒称本轮重跑这些 GUI**；
架构 msg_db6bb4900ab6 仍仅归属只读源码终审，未亲跑。
前文最初基线 Python 42 规则结果只保留为其原扫描输入的历史证据，
不将它任意外推到含新增后端的 main。
本轮对实际 Python/规则扫描输入与 32d7fec 后端合入轮逐字节核对，
仅在等价成立时复用事项 60 实际 main 487 所含规则/分层验证，不运行无关 Python 全仓。

本卡代码有限闭环仍为 Arena 极简中文首页与只读大屏的独立 fakeAPI 验收。
本轮不启动真实 Arena 联合服务，不验证模型/API/费用或真实 DeepSeek 一局，
也不重启、刷新或改动用户 22916/8427/T31 演示、manifest/token/SQLite。
实际同源 ASGI/浏览器联合运行及单局 $0.50 / 总计 $2.00 封顶的真实整局仍待事项 62。
初审隔离事故、协调者离线修复归属、两处验收前提更正与旧红日志，以及 86e 报告原件与纯格式证明均保留。

### 实际 ff-only 后的首轮红色结果与缓存隔离修正

本轮已实际将 main 从 32d7fec fast-forward 至
`a8e6d6dd4f297c2e655b4af0eb16364f710570d4`，
tree 为 `7c31ddc9845cd7d8d6f58a360b1aca051ece1a6f`，分支/main 当时双 clean；
真实原始 stdout 保存在本轮回执目录的 `main-ff-only-merge.log`。
该事实不 reset/amend/rewrite，也不因随后测试失败伪称尚未合入。

该 tip 分支第一次 466/466 通过；实际 main 第一次为 **465 过、1 败**，
失败在冻结的 `projection-compiler.test.ts`：原内部 tsc 子进程
expected-rejections 在 30000ms 后返回 status=null、无 stdout/stderr。
`main-frontend-466.log`、`failed-main-projection-inputs/` 和 `interruption.json`
保留完整原红、consumer/types 与当时状态，不把超时直接断言为缓存路径根因。

另查明本轮隔离遗漏：该既有测试把 mkdir/mkdtemp 硬编码至实际
`web/node_modules/.cache`，因此首次分支/main 测试已留下其 fixture 目录和缓存 mtime。
Vite 外置 cacheDir/native loader 没有覆盖这个独立测试路径；
本轮最初指纹也未包含 `.cache`，故不能声称全过程共享缓存零写入。
这是本任务执行隔离失误，不归为产品代码缺陷，tracked clean 不能掩盖它。
前述 Node 只读隔离方案不撤销这一已发生的例外；没有猜删 fixture、回退 mtime 或执行 cleanup。

协调者答复 `msg_b840a2fb4b88` 批准只在仓外 Node preload 精确重定向
上述两个真实 `.cache` 的 mkdir 与 `t28-projections-` mkdtemp 前缀。
目标是本任务完整复制且逐文件 mode/hash 全等实际 main、同 lock 的独占 node_modules 副本；
原真实源、生产/测试/断言、tsc 命令与原 30000/60000/65000ms 阈值均不改。
ESM fs/promises named export 绑定与不匹配路径原行为已核验；
子进程自然使用 mkdtemp 返回的真实外部目录，不伪造 stdout/exit 或过滤失败。
preload 源码/hash、匹配前缀、实际返回目录和每次调用均在回执分列。

隔离后先定向亲跑原投影回归通过，真实执行 **15 个 compile cases、9 个 mutants、
5 个 runtime 原坏值拒绝及 nested 拒绝**；对应 `main-projection-isolated-directed.log`
与 `directed-projection-proof.json`。新 consumer/types 和原失败输入逐字节相同，
schema 与原失败 HEAD 的字节相同；这证明隔离后实际通过，不证明已定位首次超时原因。
从事故后新建 `.cache` 文件/目录 mtime 与哈希基线开始，定向运行未再写共享缓存。

本节是已发生事实的普通文档增补，进度仍仅原唯一行；
最终分支与实际 main 的隔离后全 466 及剩余门禁、再次精确 ff-only 文档推进、
源绑定 main 外置 dist、全部保护和写权归还，以本轮 `receipt.md/json` 最终实测为准。
旧 465/1 红、第一次缓存遗漏、临时进度表头准备红及原架构/作者/独立证据归属均保留。
不冒称用户演示已切换或真实同源/DeepSeek 实局已验，事项 62 仍待协调者另行执行。
