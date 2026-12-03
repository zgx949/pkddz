# 架构与运行边界

本文是当前模块职责、调用链和不变量的唯一架构说明。
字段约束见 [接口规范](reference/interfaces.md) 与 [冻结 schema](schemas/wire-v0.6.schema.json)；
历史裁决见 [decisions](reference/decisions.md)，历史进度不作为当前验收结论。

## 一页模块地图

Python 源码根为 `src/pkddz/`，公开入口由各一级包的 `__all__` 声明。
同一领域可分子包，不能以目录深度绕过一级依赖守护。

| 包/子目录 | 职责与入口 |
| --- | --- |
| `core/` | 牌、牌型、合法动作、计分；纯函数，不持有网络/数据库 |
| `store/` | SQLite 事实、JSONL、角色/叫抢 sidecar；`audit/` 与 `security/` 隔离持久审计和脱敏 |
| `engine/play/` | 出牌状态折叠、玩家观测、回合、预算、幂等与判罚 |
| `engine/bidding/` | 物理席叫抢、重发牌、锁定地主与决策事实 |
| `stats/` | 统计、排行、置信区间与 CLI |
| `agents/bots/` | 离线随机/贪心选手 |
| `agents/runtime/` | 一席一局驱动、重试、单回合恢复与本地保底 |
| `agents/llm/` | PydanticAI 四协议、供应商错误/usage 归一化 |
| `agents/tooling/`、`bidding/` | 玩家工具、窄提交绑定与竞叫工具 |
| `agents/prompts/`、`performance/` | 提示词、角色表演与公开斗嘴上下文 |
| `agents/audit/`、`mcp/` | 调用审计/费用、可选 MCP 传输 |
| `tournament/` | 牌组、轮座、赛道与运行调度 |
| `tts/providers/` | 导入 WAV、本地 say、可选 Seed3 |
| `show/compile/`、`show/showmatch/` | 事实到时间轴、覆盖编辑、叫抢/出牌双流演出 |
| `server/bootstrap/` | manifest、资源、应用生命周期与静态站点组装 |
| `server/runtime/` | 唯一 registry、controller、driver 与运行身份 |
| `server/arena/`、`showmatch/live/` | 两种建局、准入和活体会话 |
| `server/showmatch/` | 竞叫到出牌桥、归档、恢复与历史对账 |
| `server/budget/`、`providers/` | 共享费用账本、配置/凭据绑定与 SDK 组装 |
| `server/roles/`、`audit/` | 固定物理角色、只读日志与 inspection 投影 |
| `server/director/`、`http/` | 裁判、覆盖发布、媒体、玩家 HTTP 与 WS 同步 |
| `cli.py`、`server/{serve,app}.py` | 稳定 CLI、服务启动与可注入 FastAPI 工厂 |

前端根为 `web/src/`，测试根为 `web/tests/`；手工入口放 `web/fixtures/`。

| 前端层 | 职责 |
| --- | --- |
| `pages/` | 路由和页面级组装 |
| `arena/{session,view}/`、`showmatch/{session,view}/` | 两类会话状态与展示选择 |
| `controls/{arena,showmatch,settings}/` | 开局、控制、供应商设置 |
| `table/{happy,cards,bidding,frame,overlay,broadcast,drama}/` | 欢乐牌桌、牌、叫抢与播出叠层 |
| `director/{session,editor,preview}/` | 导演同步、编辑与预览 |
| `audit/{agent-logs,inspection}/` | 脱敏日志抽屉与模型请求检查 |
| `audio/{transport,voices,bidding,bgm}/` | 播放生命周期、人声、叫抢与音乐 |
| `stage/{characters,render,environment,scene}/` | 立绘、3D 场景、镜头与资源生命周期 |
| `api/` | HTTP/WS 客户端与 DTO 消费 |
| `timeline/` | 纯时间轴求值，任意 seek 可重算 |
| `shared/` | 生成契约、通用工具与 UI 基础 |

## 一级依赖允许集

下表精确对应 `tests/test_layering.py::ALLOWED`，不含自身。
单元格列出的每一项均可直接依赖；空集表示不能依赖任何其他一级包。
它是允许集，不能用一条简化箭头链推导额外权限。

| 包 | 允许依赖的其他一级包 |
| --- | --- |
| `core` | ∅ |
| `store` | `core` |
| `engine` | `core, store` |
| `stats` | `core, engine, store` |
| `agents` | `core, engine, store` |
| `tts` | ∅ |
| `show` | `core, engine, store, tts` |
| `tournament` | `core, engine, store, stats, agents` |
| `server` | `core, engine, store, stats, agents, tts, show, tournament` |

跨一级包使用公开接口，不导入私有名字；包内模块图仍必须无环。
深层模块按第一个包名归属，不能从 `agents/llm/` 反向依赖 `server/providers/`。
运行行为依赖注入，不通过函数内 import 隐藏循环。
详细代码限制见 [编码规范](reference/coding-standards.md)。

## 前端导入边界

规则源为 `web/tests/architecture/import-boundaries.ts`，由语法树提取
import、export-from、字符串动态 import；注释和普通字符串不是导入。

- `shared` 不能导入任何 feature 层。
- `timeline` 不能导入自身以外的 feature 层，可以使用 shared。
- `api` 不能导入 `pages, controls, table, director, stage`。
- 所有下层 feature 与 shared 均不能反向导入 `pages`。
- feature 集为 `pages, arena, showmatch, controls, table, audit, director, audio, stage, api, timeline`。
- 相对与根相对导入去掉 query/fragment 并规范化后必须落在 `src/` 内。
- `file:`、Windows 盘符、反斜线根路径以及越出源码的导入直接拒绝。
- npm 包导入由包管理处理，不因此获得访问仓外文件的权限。

测试和手工 fixture 不能混入生产入口；这与运行时“是否执行”无关。
三份生成契约保留在 shared，不能复制到各 feature 自定义一份类型。
守护覆盖新目录，无例外目录或路径白名单。

## 主数据流

```mermaid
flowchart LR
  UI[欢乐首页 / 控制面板] --> HTTP[server HTTP 准入]
  HTTP --> OWN[唯一 Arena / Showmatch owner]
  OWN --> BID[竞叫引擎与双流桥]
  BID --> RUN[registry / controller / driver]
  OWN --> RUN
  RUN --> AG[Agent 工具与可选 LLM]
  AG --> ENG[比赛引擎与预算边界]
  ENG --> DB[(SQLite 事实与审计)]
  BID --> SIDE[(竞叫 journal / 角色 sidecar)]
  DB --> READ[只读快照 / 历史对账]
  SIDE --> READ
  READ --> SHOW[show 编译 / overrides / TTS 选择]
  SHOW --> CLIENT[Timeline / HTTP / WS]
  CLIENT --> EVAL[前端纯 timeline 求值]
  EVAL --> PIC[欢乐牌桌 / 专业舞台 / 导演预览]
  EVAL --> SOUND[人声 / 叫抢 / BGM]
```

这里的箭头表示信息流；Agent 不可直接依赖 server 或 show。
SQLite 与 sidecar 是独立持久边界，读投影不能变成第二个比赛写者。
视角和上帝视角只影响可信裁判展示，不扩大模型的玩家观测。

## 三条主调用链

### 建局与出牌

1. `server/arena/arena_api.py` 接收同源本机请求。
2. arena 会话在共享准入锁内完成配置、预算和活跃局检查。
3. runtime registry 注册唯一 engine owner，controller 管理 driver 任务。
4. Agent 只收到本人观测，经 tooling 提交动作；engine 验证回合/座位/幂等身份。
5. store 持久化事实与真实调用审计，show 编译读取这些事实。

开始、暂停、恢复、停止只经可信 owner/controller；页面不创建并行驱动。
被拒绝的准入不会偷偷创建 SDK、扣费或发布半成品对局。

### 叫抢 → 出牌

1. `server/showmatch/live/` 建立物理席竞叫 owner 与 journal。
2. 每次模型请求先预留费用、落盘 BidRequestStarted，再进入 SDK。
3. 真正响应或错误经 BidCallAudited 记录，之后才接受工具或本回合保底。
4. 地主锁定后 `showmatch_bridge.attach_play` 以同一 game_id 连接规范出牌引擎。
5. 出牌 driver 仍由同一 registry/controller 管理，沿用共享账本。

叫抢物理席稳定不变；桥把地主映射为 canonical play seat，再维护双向映射。
角色、公开斗嘴、叫抢 WAV 以物理席为准，不能因地主轮转交换角色。
重发牌次数、单回合重试、工具预算和时间上限保持有界。
有效文本无工具可获一次 TOOL_REMINDER；空响应/结构错误经审计后按配置本回合保底。
保底只处理可恢复模型故障，不能掩盖未知费用、审计失败、编程异常或用户取消。

### 事实 → 演出 → 浏览器/音频

1. director/历史读取路径获取 SQLite 事件及经过校验的 sidecar。
2. `show/compile/` 与 `show/showmatch/` 产生确定性 Timeline，覆盖不改比赛结果。
3. HTTP 提供 timeline/媒体，WS 同步 playhead、camera 与 load。
4. `web/src/timeline/` 纯求值后，欢乐牌桌、专业舞台和导演预览消费同一状态。
5. audio transport 以真实 playhead 管理 seek、静音、暂停和资源清理。

浏览器静音为默认；恢复播放不把旧语音积压成一串。
公开斗嘴只能使用公开事实，不能把其他席私有手牌塞进提示词。
3D 场景与音频有独立生命周期，卸载、切局和取消必须清理资源。

## 不可破坏不变量

### 所有权与准入

一局只有一个 registry owner、一个 controller 管理的 driver。
经典/叫抢共享同一准入锁、费用身份与活跃局限制；不能通过切换模式绕过。
只读历史 GET 不重建 owner、SDK、Agent 或后台任务，不触发新请求或恢复比赛。
持久恢复通过显式操作完成；浏览器重连不等于恢复写入。

### 预算与未知费用

付费尝试先按最坏情况 reserve，再以真实 usage settle。
预留失败不得出现 Started、SDK HTTP 或伪造调用审计。
usage 缺失、取消后未知执行、审计落盘失败均保留不确定性。
费用未知不等于零；budget limit 开启时未定价供应商不可准入。
关闭预算仍记录可得费用与未知态，不伪造累计精确金额。
单回合保底保留已发生调用成本和顺序，不重新分配 game_id 绕过总 cap。

### SQLite 与 sidecar 对账

SQLite 事务与 journal/角色文件不是跨文件原子事务。
`server/showmatch/showmatch_history.py` 对齐 journal、canonical game 与调用账本；
不完整或冲突状态显式报告，不自动“补写成功”掩盖不确定执行。
桥接失败不能再建第二个 canonical game。
导演覆盖发布以版本校验处理冲突；503 不确定结果需检查持久事实后显式恢复。
对账与恢复的权限/字段见接口规范及 Q-021～Q-023，不能由 UI 猜测成功。

## 私有安装与 Git 树

Git 保存源码、无秘密模板、规范、测试和已登记素材。
默认私有 home 是检出目录下的 `.local/pkddz/`，所有路径以下相对此 home：

```text
serve.json
credentials/
  referee.token
  providers.env
  gateway.env
data/
  facts.sqlite
  arena-ledger.json
  showmatch-journals/
  audio/
  overrides/
web-dist/
frontend.sha256
```

manifest 的相对资源基于 manifest 所在目录解析；不能改成当前 shell cwd。
安装/凭据目录为 0700，凭据文件为 0600；网关 origin 与 key 绑定在同一私有文件。
`PKDDZ_LOCAL_DIR` 只显式选择另一独立 home，不自动发现其他安装。
启动器校验私有构建必须位于 home/web-dist；源码指纹控制重建。
迁移通过停写声明、锁与 SQLite backup API 复制，不能裸拷贝活动 WAL。
操作细节见 [本机安装指南](guides/local-installation.md)。

## 稳定入口与契约

- CLI：`pkddz` → `pkddz.cli:app`；`python -m pkddz.server.serve`。
- Shell：`scripts/{prepare-local,start-local,build-local}.sh`。
- HTTP：`/api/arena/*`、`/api/showmatch/*`、`/player/tools*`、`/referee/*`、`/media/audio/*`。
- WS：`/ws/sync`；director 需认证，stage 仅本机匿名只读；token 禁入 query。
- 页面：`/`、`/?mode=happy-call-rob`、`/?arena=stage`、`/director`、`/stage`。
- 机器源：`docs/schemas/wire-v0.6.schema.json` 保持冻结。
- 生成器：`web/scripts/export_contracts.py` 从真实后端公开类型与接口规范取样。
- 三份生成物：`web/src/shared/{types.ts,contracts.schema.json,contract-samples.ts}`。
- `npm --prefix web run gen:types -- --check` 校验三份字节漂移，不能手修生成文件。

## 可选依赖与外部进程

基础 CLI 不应因帮助/规则命令装载 server/LLM/MCP 的可选 SDK。
`server`、`llm` extras 由真正运行路径显式选择；测试使用 mock HTTP，供应商无隐藏 SDK 重试。
Seed3 需要显式云凭据；macOS say 依赖系统进程；导入 WAV 仅消费本地录音。
录制/离线输出依赖 ffprobe/ffmpeg/浏览器或 OBS 等外部能力，默认测试不证明真实录制验收。
真实 VRM 需同源资源目录、许可与已重定向动画，当前 catalog 为空。
媒体来源和两首待授权 BGM 的发布限制见 [CREDITS](../assets/CREDITS.md)。

## 守护与维护

后端：`tests/test_layering.py`、`tests/test_code_rules.py`、`tests/test_backend_layout.py`。
前端：`web/tests/architecture/`；契约：`web/tests/contracts/`。
业务测试按领域镜像放在 `tests/{core,engine,agents,server,show,store,tts,tournament,stats}/`。
浏览器合成入口见 [fixtures](../web/fixtures/README.md)，默认不访问真实供应商。
运行完整离线门禁与 40/400 行规则见 [CONTRIBUTING](../CONTRIBUTING.md)。
