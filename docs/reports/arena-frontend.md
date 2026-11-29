# 事项 61：极简 Arena 中文首页（前端独立交付）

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

| 检查 | 结果 | 秒 | 日志 SHA256 |
| --- | --- | ---: | --- |
| 原测试：`npm test -- --run --exclude 'src/arena/**'` | 374/374，exit0 | 16.0838 | `eea615172c27db22b61afc915f62ee66e4f8eaaeaf3bc6e156f535d821991de4` |
| 最终全量：`npm test -- --run` | 原374 + 新56 = 430/430，exit0 | 18.8324 | `a7a84fab3a6f14aa6475fa20d531e5ade0ab356a171729f7df028aef7a3137a6` |
| 最终 `npm run typecheck` | exit0 | 见总账 typecheck-final | 见对应日志总账 |
| `npm run build -- --outDir /tmp/arena-frontend-61/dist --emptyOutDir` | exit0，含 typecheck | 4.5885 | `7abd2f043a091355f8a40b343419b2b902422533ab03f7834aceaad37ce6ccb6` |
| `npm run gen:types -- --check` | 三产物无改动，exit0 | 0.6861 | `595558b72caba6bd2fca1705b5ac53dfcbe63f4632528e9ed98a8e80d9768958` |
| `npm run gen:types -- --out-dir /tmp/arena-frontend-61/generated` | 临时重生，exit0 | 0.6029 | `43a27e58d272fc2bebd29d8d14fb9f204211ef21ec4ae60e7a17b0f3b72bb6d3` |
| 新源码 TS AST/行宽检查 | 29 TS/TSX/CSS 文件，零发现，exit0 | 0.2354 | `56e51fa095d4fbd59bded074d4e6484e257cc988d05425109f21a6ef7663cc7b` |
| `uv run pytest tests/test_code_rules.py tests/test_layering.py -q` | 原42项通过，exit0 | 3.0032 | `45e00f2cc162072e381af0198bc09a54daa73544fa9cd47b4ed25760a061c4aa` |
| 隔离 Chrome headless 浏览器 | 几何、控件、只读与回退通过，exit0 | 19.2285 | `e31c786bba2cfd9cc119b93fd75193765d75db1d45481079e0242af118f38ffb` |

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
