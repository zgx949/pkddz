# Item102：三物理席名字、人设、音色与本机方案

本候选基于独立分支 `zgx949/custom-seat-personas`；起点 HEAD 为
`80a3adbacefd01b882d6553360533ebcd2af0a17`，tree 为
`62178cfd03420e9f65ede2b37270133f3bfc6577`，起点 clean。
祖先及检出目录未发现 AGENTS.md；遵循 04/06 和现有 100 spectator / physical
projection。协调者通过 `msg_3a29c1a388b2` 批准最小角色契约，通过
`msg_9940793ce901` 批准发牌 revision、serve 展示、迁移和公开 PlaySegment 接线。
交付 SHA/tree 随最终 worker_done 提供，避免报告自引用。

## 行为与契约

经典及叫抢的“选手与设置”保留每席模型选择，新增物理席 A/B/C 的昵称、人设与音色。
昵称 1–16 字，短人设最多 240 字；custom 必须非空，preset 必须空 custom_style。
严格字符串、三元组、枚举和 extra forbid，拒绝控制/格式字符及 HTML/tag 字符。
角色只影响演出；JSON 引号保护名字和用户风格，不作为工具或规则指令。
Bot 对三种原 preset 使用固定台词，neutral/custom 使用诚实的固定友善降级。
页面明确说明这些 Bot 不会理解自由人设，选择音色不会自动试音。

两 create API 增加可选 `roles` 物理席三元组，每项为：

```json
{"display_name":"掌柜", "persona_id":"custom", "custom_style":"温柔幽默，说话简短", "voice_profile":"sichuan"}
```

`persona_id` 为 pepper/tvb/sichuan/neutral/custom；`voice_profile` 为
playful/tvb/sichuan。`GET /api/arena/role-options` 复用本机/同源 guard，只提供静态
四 preset、三音色、默认角色和限长，没有发现供应商、试音或模型调用。
`ArenaCreate`、`ShowmatchCreate`、`ShowmatchRoleOptions`、角色及公开 labels 均机械
导出为前端 schema/types；旧请求可省略 roles。

localStorage 的 `pkddz-seat-plan/v1` 保存模型与角色方案；保存/恢复/刷新只改变下一局
输入。当前局的名字、牌桌、字幕称呼、气泡/思考名、Prompt 与声音取服务器快照。
用户可给 Bot 取任何昵称，真实 agent/provider/model 身份不变；经典立绘优先从完整
可信 participant ID 映射，避免昵称使模型变成 Bot 或使 Bot 冒充模型。

## 不可变快照、历史和归属

服务器私有路径为 `database.parent/seat-role-snapshots/<game_id>.json`。
格式 `pkddz-seat-roles/v1` 包含 game_id、customized、performance_enabled、三席原始
选择、resolved_persona 全部固定文本、resolved_voice_id 及 canonical SHA-256 identity。
identity 用于完整性与缓存，**不是认证**。读取拒绝错局、损坏、额外字段、权限错误、链接
和非普通文件；逐层 NOFOLLOW，私有目录 0700、文件 0600，fsync 后独占 link 发布，拒覆盖。

创建在原串行准入内同步写角色，发生在 facts/journal/launch 前，不产生 await 取消窗口。
经典 snapshot 发布失败时还未 claim；叫抢 opening 先 anchor 并保留失败 owner，能显式停止。
后续失败/取消保留原有启动 Task、opening 和共享准入语义，不清理其他局或丢弃未知 owner。
每次 GET 不补造快照；只有真正缺 sidecar 的旧局使用原固定默认。未传 roles 的新局仍保存
resolved 默认，但旧显示名、默认 revision、旧互怼名字和 Bot 数字席称呼保持兼容。

showmatch compiler 仅增加可选 keyword-only seat_presentations，验证真实物理席与
participant ID，再沿真实 engine_to_physical 映射；没有重建第二套 compiler 或伪改 Header。
公开 live/timeline roster 的展示名可取昵称，真实 Header、actor_kind、provider、model_id、
participant、canonical facts 均保留。role_labels 只公开 display_name/voice_profile，不含风格。
本席风格只进入本席 Prompt；跨席公屏只有公开名字、动作与真正已接受 taunt，不带 reason、
自定义风格、底牌或私牌。reason 仍是观众演出字段，不读取模型隐藏 CoT。

经典 source cache identity 与自定义输出 base revision 纳入角色快照 hash；叫抢外层和
嵌套 play revision 同样绑定 hash。发牌初始化从纯快照 helper 得到 base rev，1800ms 初始化
不增加 TTS、上游调用或等待演出。导演 override 继续保持 `base_rev + 1` 与 409 边界。
完整 SpeechRequest fingerprint 与 TTS 缓存实现未改变。

叫抢继续使用原 12 条 inline WAV，素材字节未动；profile 选择素材组，物理席只在旧局缺
选择时决定旧默认。出牌沿同一 profile 的实际 voice ID 编译，视角与地主轮换不改变音色。
BGM duck、原 StageAudio 单 Context、解锁、末尾播放和去重实现均保留。

迁移在原源锁与 SQLite BEGIN IMMEDIATE 内 strict 验证并独占复制已有角色 sidecar；
缺目录兼容旧源，损坏/hash/错局/文件链接/目录链接/父链接均拒绝，失败不发布安装目标。
备份/恢复须将该目录与 facts/ledger/journals/audio/overrides 一并保持；不应单独删除角色
目录，否则会被视为确实没有角色快照的旧历史。没有执行真实安装迁移或访问真实 .local。

## 验证与证据

验证全部为 Fake SDK / MockTransport、隔离 SQLite/journals/ledger 与本地 WAV；
未读取真实 Key、未调用真实模型/云 TTS、未使用付费探针。模拟 usage/cost 不代表账单。
未修改 main、PROGRESS、8427、runtime_driver/ws、101 timing 测试、冻结 wire/Timeline/Clip、
engine/bid facts、tools schema、数据库核心 schema、费用或凭据 guard。

- 新增/相关聚焦检查：109 passed，含两模式真实 Prompt、preset/custom、三协议 + DeepSeek、
  非 0 地主、重启历史、快照原子/权限/损坏、HTTP 非法输入、取消与失败 owner、迁移和规则。
  `/tmp/item102-final-focused.txt`。
- pending TTS 时后台真实 driver 可独立完成、旧局缺快照不回填、规则/分层：44 passed；
  `/tmp/item102-final-isolation-rules.txt`；两项隔离本身 2 passed，`/tmp/item102-isolation.txt`。
- 旧默认公屏/混合 Bot 三项回归修复后 3 passed，`/tmp/item102-banter-fixed.txt`。
  首轮完整回归发现旧默认公屏名被昵称覆盖，定向修复后还发现默认 Bot 指名方式变化；
  现在默认分支恢复原称呼，显式角色才用昵称回怼。原失败日志保留。
- 完整前端：118 文件 / 1177 passed，`/tmp/item102-final-web.txt`；包括 3×3×4 素材字节
  映射、旧声音回退、单 Context/duck/终局/去重、100 暗牌 OS 和本机保存恢复。
- 生产 build/typecheck 通过，`/tmp/item102-build3.txt`；gen:types --check 通过，
  `/tmp/item102-gen-final.txt`。仅既有 Vite 大 chunk 提醒、Node 本地存储实验提醒和预期
  synthetic asset rejection 的测试日志，不作为真实媒体试听证明。
- 完整后端：6512 passed / 65 deselected / 2 warnings，936.80s；
  `/tmp/item102-final-backend-rerun.txt`。既有 pytest iterable deprecation 与 Gemini
  MediaModality 提醒未改变。原完整失败为 3 条旧默认公屏断言及 1 条函数长度，
  `/tmp/item102-final-backend.txt` 原样保留，不将失败重写为通过。
- 最后为通过长度规则，把 canonical RulesConfig 构造同语义提取为 play_rules；
  没有改变规则输入、动作、费用或控制。上述完整进程在此提取前已启动；最终源树另重跑
  规则/分层 + 两模式角色集成 + 三条旧互怼，共 51 passed / 62.11s，
  `/tmp/item102-final-extraction.txt`。精确交付树包含这个提取，完整运行与最后提取的边界
  如实保留供独审，不冒称完整进程重新加载了提取后的函数。
- ruff 全 src/scripts/tests 通过；format 全仓 621 files already formatted；mypy
  221 source files 通过，日志见 `/tmp/item102-ruff-final3.txt`、
  `/tmp/item102-format-final3.txt`、`/tmp/item102-mypy-final3.txt`。
- Bot 风格与物理席独立的 15 项纯演出探针通过：三个 preset、neutral/custom 各放到三席，
  TVB/川渝语气保持所选 profile，neutral/custom 固定中性；
  `/tmp/item102-evidence/bot-profile-probe.json`。不改变 Bot 选牌。

普通 Orca 内置浏览器访问独占 `127.0.0.1:19472` fixture，真实生产 build，无 HMR。
实际完成昵称/自定义/中性/三声互换、保存、刷新、下一局和两次同 fixture 重启；没有通过
DOM 直接修改 React 业务状态。读取 DOM/GET 用于核验结果。初始窗口实测 542×822/DPR2，
另设定并实测 1440×1100/DPR1；导航会重置 viewport，因此截图按实测尺寸标注。

经典首局名字为“武侠掌柜 / 冷静牌友 / 港风大姐”；编辑保存“下一局掌柜”后首局及重启
导演回放仍为原名、原三 voice ID 和原 rev，下一经典局才使用新名。叫抢地主为物理席 C，
engine_to_physical=[2,0,1]；A/B/C 的 voice profile 为 sichuan/playful/tvb。关闭上帝视角，
依次 C/A/B，只本席手牌展开，OS 分别只出现对应物理席的演出独白；Context 创建计数均为 1。
计数只是包装原生 AudioContext 构造器观察，没有绕过可信 click 或自动解锁，随后普通点击
静音。bid/play 单 Context 与末尾/去重另由完整前端套件覆盖；未主观试听或声称验证云音质。
叫抢重启后普通只读页面为 history_readonly，原角色 sidecar SHA256 前后均为
`2d4540d042b9908174320f505de4345d08a81f7439ecfcdce06a0f944f5f24bb`。

脱敏浏览器证据目录 `/tmp/item102-evidence/`：

- `browser.json`：局 ID、物理映射、每视角 DOM 观察、Context 计数与历史 hash。
- `classic-next-game-1440.png`：下一局新名、真实模型立绘及字幕称呼。
- `role-drawer-restored-542.png`：刷新后的普通编辑器与已保存方案，已实看并修正标签对比度。
- `happy-perspective-b-hidden-542.png`：地主 C、视角 B、对手暗牌与仅本席 OS。
- `happy-restarted-history-542.png`：重启后的历史只读页面。

可复现普通浏览器 fixture：`uv run python -m tests.server.seat_roles_browser --port 19472`，
每次创建全新私有临时资源；该工具禁止 8427，全部 SDK 被离线 transport 替换，TTS 只有本地 WAV。
现有隔离 fixture 与截图保留供独审；作者结束时仅清退自己启动的 fixture 服务。


## 交付边界与逐路径核对

净改 58 个路径，包含 4 个 server 角色叶、必要的 provider/source/API/展示接线、两模式
共用编辑器、机械生成产物、镜像/集成测试、迁移增量与本报告。完整逐路径清单在
`/tmp/item102-evidence/changed-paths.txt`；最终统一 diff、numstat、每路径 blob、SHA/tree
和 clean 状态在同目录 `changes.diff`、`numstat.txt`、`delivered-blobs.txt`、
`delivery-tree.txt`、`status.txt`，以最终 handoff SHA 为准。

冻结路径净 diff 为零：05/wire schemas、engine/store/tts、runtime_driver/ws、
费用账本/预算/roster/local guard、PROGRESS、原 inline WAV。没有吸收或改写 101 提交。
main 仍是上述基线；没有 checkout/合 main、push、部署或接触生产服务。
作者候选交付待独审；不能把本报告当作独审通过或真实模型/TTS 音质验收。
