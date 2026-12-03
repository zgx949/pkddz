# PKDDZ · AI 斗地主 3D 擂台

本地运行的 LLM 斗地主竞技场：真实规则与事件事实驱动，欢乐牌桌与导演播控共享同一对局。

三个 AI 同桌打牌，也能使用内置 Bot 零 key 体验。
比赛结果来自规则引擎；镜头、台词、配音与动画是事实的演出投影。

![当前欢乐牌桌：三席 Bot 合成局](docs/assets/happy-table-preview.png)

当前实现的欢乐首页，使用独立本机安装、三席贪心 Bot、合成历史与默认静音截取。

## 能做什么

- **双模式**：经典出牌与欢乐叫抢；叫、抢、重发牌与出牌共享一局身份。
- **三席角色演出**：固定物理席角色、立绘、公开牌桌斗嘴，私有手牌保持隔离。
- **四协议模型适配**：PydanticAI 接入 Chat Completions、Responses、Messages、GenerateContent；内置随机与贪心 Bot。真实供应商需显式配置。
- **默认静音音频**：支持人声、各席叫抢 WAV 与 BGM；本地 `say`、导入 WAV 和云 Seed3 各有依赖，按需启用。
- **欢乐视角**：切换观看座位、上帝视角开关、出牌与抬牌动效。
- **本机控制与审计**：免 token 的脱敏 Agent 日志抽屉、四家模型配置面板、共享费用账本；模型配置写入仍受本机边界保护。
- **演出与播控**：只读大屏、导演编辑与同步、专业 3D 舞台、确定性时间轴回放。真实 VRM、录制与离线视频输出另需可选资源和工具。

## 三步快速启动

需要 Python **≥3.12**、[uv](https://docs.astral.sh/uv/)、npm，以及 Node
**20.19+（20.x）、22.12+（22.x）或 24+**。在克隆后的仓库根执行：

**1. 安装依赖**（首次安装可能联网；不会调用模型或 TTS）

```bash
uv sync --extra server --extra llm
npm --prefix web ci
```

**2. 创建空安装并检查**

```bash
./scripts/prepare-local.sh --new && ./scripts/start-local.sh --check
```

`--new` 仅用于全新空历史，目标已存在会拒绝。
已有本机安装请运行 `./scripts/prepare-local.sh`，**勿加 `--new`**。
旧预览迁移见 [本机安装指南](docs/guides/local-installation.md)。

**3. 启动并在页面开局**

```bash
./scripts/start-local.sh
```

打开终端输出的本机地址（默认 `http://127.0.0.1:8427/`），选择三席 Bot 后点击开局。
默认不自动开局；未配置真实供应商时只显示可用 Bot。
按 **Ctrl+C** 关闭当前服务，历史与账本保留。
端口占用时会拒绝启动；独立安装可用 `--port 18427` 指定其他端口。

`--check` 只检查配置、依赖、资源与构建状态，不监听或请求上游。
准备和普通启动会按源码指纹构建前端，输出进入该安装的私有 `web-dist/`。
普通重启不会运行依赖安装或联网升级。

## 路由与入口

| 地址 | 用途 | 写入边界 |
| --- | --- | --- |
| `/` | 欢乐布局的经典出牌与本机控制 | 用户显式开局 |
| `/?mode=happy-call-rob` | 欢乐叫抢 → 出牌 | 同一局、同一账本 |
| `/?arena=stage` | 经典对局只读大屏 | 隐藏开局控制 |
| `/director` | 导演选局、编辑、预览与发布 | 裁判 token 认证 |
| `/stage` | 专业舞台与同步播出 | loopback 匿名只读 |

欢乐叫抢也可组合 `?mode=happy-call-rob&arena=stage` 进入只读大屏。
导演认证从本机 `credentials/referee.token` 文件读取；不要把 token 加到 URL。
手工预览与合成场景见 [前端 fixture 指南](web/fixtures/README.md)。

## 我要改什么 → 去哪里

后端路径以下均相对于 `src/pkddz/`；测试从仓库根运行。

| 修改目标 | 主要落点 | 对应测试入口 |
| --- | --- | --- |
| 牌型、合法动作、计分 | `core/` | `tests/core/`、`tests/oracle/` |
| 回合、预算、事件、叫抢 | `engine/play/`、`engine/bidding/` | `tests/engine/` |
| 模型协议、提示词、工具安全 | `agents/llm/`、`agents/prompts/`、`agents/tooling/`、`agents/runtime/` | `tests/agents/` |
| 建局、共享预算与角色 | `server/arena/`、`server/showmatch/live/`、`server/budget/`、`server/roles/` | `tests/server/arena/`、`tests/server/showmatch/` |
| 供应商与本机设置 | `server/providers/` | `tests/server/providers/` |
| 欢乐布局、牌与叫抢动画 | `web/src/table/{happy,cards,bidding}/` | `web/tests/table/`、`web/tests/showmatch/` |
| 角色与 3D 舞台 | `web/src/stage/{characters,render,environment}/` | `web/tests/stage/` |
| 语音、叫抢声音与音乐 | `tts/providers/`、`web/src/audio/` | `tests/tts/`、`web/tests/audio/` |
| 导演与审计 | `server/director/`、`server/audit/`、`web/src/director/`、`web/src/audit/` | `tests/server/director/`、`web/tests/director/`、`web/tests/arena/` |
| 契约与生成类型 | `docs/schemas/`、`web/scripts/`、`web/src/shared/` | `web/tests/contracts/`、`gen:types -- --check` |

```mermaid
flowchart LR
  UI[欢乐牌桌 / 导演 / 舞台] --> API[server 组装与权限]
  API --> DRIVER[agents / tournament 驱动]
  DRIVER --> ENGINE[engine 回合与预算]
  ENGINE --> CORE[core 纯规则]
  ENGINE --> STORE[(store 事实与审计)]
  STORE --> SHOW[show 演出编译 + tts]
  SHOW --> UI
```

图表示主数据流。完整依赖允许集、调用链与不变量见 [架构](docs/ARCHITECTURE.md)。

## 配置与费用

内置 Bot 不需要 key。真实模型和云语音只在显式配置、选择并执行相应操作时启用。
配置模板 [local.example.json](config/local.example.json) 与
[providers.env.example](config/providers.env.example) 只说明字段与变量名。

实际安装默认在被 Git 忽略的 `.local/pkddz/`：

| 相对安装路径 | 内容 |
| --- | --- |
| `serve.json` | 私有运行配置，相对路径以该文件目录为基点 |
| `credentials/` | 受限权限的裁判 token、供应商与网关文件 |
| `data/facts.sqlite` | SQLite 事实、调用审计与 WAL |
| `data/arena-ledger.json` | 跨经典/叫抢共享费用账本 |
| `data/showmatch-journals/` | 叫抢与角色历史 sidecar |
| `data/audio/`、`data/overrides/` | 音频缓存与导演覆盖 |
| `web-dist/`、`frontend.sha256` | 私有构建与源码指纹 |

目录权限为 0700，凭据文件为 0600。key 写入私有文件，不写入 JSON、命令行或提交。
`PKDDZ_LOCAL_DIR` 可显式选择另一独立安装；仓内仅允许忽略的 `.local/` 子树。
长期安装不能落在临时目录；测试使用隔离 fixture。

网关文件将目标与 key 绑定，示例目标为：

```dotenv
SUB2API_BASE_URL=https://gateway.example
```

这里只接受 HTTPS 根 origin，不接受账号、密码、查询串、fragment 或额外路径。
无显式文件时不读取环境或搜索凭据。旧 `env_file` 格式保持兼容。
更换供应商目标或模型必须提供该目标的新 key；同目标同模型的空 key 才表示保留原值。

DeepSeek、OpenAI、Claude、Gemini 的配置面板展示实际生效模型与参数。
可配置不等于已连通，启动检查不做真实 API 探测。
未知 usage/未定价调用明确显示未知费用；不会记成零。
预算开启时拒绝不可估价请求；已知定价按最坏情况预留，再按真实 usage 结算。
预算关闭也保留真实审计及费用未知态。

音频有三个独立来源：

- **导入 WAV**：离线文件，无云调用；新安装模板的录音列表为空。
- **macOS `say`**：本地进程，需系统命令及可用声音；其他平台需配置替代方案。
- **Seed3**：显式配置后才启用的收费云 TTS；默认离线测试使用 mock。

叫抢 WAV 和 BGM 属浏览器本地播放资源，解除静音仍受浏览器自动播放策略约束。

## 开发与离线验证

```bash
uv run pytest -m "not live and not slow and not perf"
uv run pytest tests/test_layering.py tests/test_code_rules.py tests/test_backend_layout.py
uv run ruff check src tests web/scripts
uv run ruff format --check src tests
uv run mypy src

npm --prefix web run typecheck
npm --prefix web test -- --run
npm --prefix web run gen:types -- --check
node web/scripts/check-projections.mjs
npm --prefix web run build
```

默认套件排除真实 API、长随机压力与性能测试；不会发送收费请求。
CI 会安装依赖，再执行离线测试、架构守护、类型检查、契约漂移检查和构建。
`gen:types` 需要完整 Python 环境；三份生成契约应一起核对，冻结 schema 不可随意修改。
只读 CLI 帮助可用 `uv run pkddz --help`。
前端开发、目录边界与预览入口见 [web/README.md](web/README.md)。

## 隐私与安全

服务面向本机 loopback；不要直接暴露公网。
本机模型设置仍可能改变后续费用，写入要求同源本机请求。
裁判写入使用独立 token，公开日志接口仅返回经过脱敏的投影。
token/key 不进入 URL、页面持久状态、日志或导出。
启动不会恢复或自动创建对局；开启真实模型需由用户显式选席开局。
报告问题前删除 key、token、私人路径、网关地址与私有 manifest 内容。
漏洞反馈方式见 [SECURITY.md](SECURITY.md)。

## 文档与贡献

- [架构与不可破坏约束](docs/ARCHITECTURE.md)
- [全部文档导航](docs/README.md)：现行规范在 `reference/`，操作指南在 `guides/`
- [贡献指南](CONTRIBUTING.md)：环境、40/400 行规则、契约与 PR 检查
- [现行技术裁决](docs/reference/decisions.md)、[历史进度](docs/PROGRESS.md)、[问题记录](docs/QUESTIONS.md)

## 许可与公开发布边界

本项目自有代码采用 [MIT](LICENSE)，Copyright (c) 2026 PKDDZ Contributors。
`tests/oracle/vendor/` 遵循上游 **Apache-2.0**，保留其原许可与来源记录。
第三方依赖和素材遵循各自许可，详见 [assets/CREDITS.md](assets/CREDITS.md)。
两首爱给网 BGM MP3 **本机保留，公开发布前待补授权或改用 CC0/本机可选音乐**；
当前保留原文件及 SHA-256，MIT 不赋予其再分发权。
[公开发布清单](docs/guides/release.md) 将音乐授权、素材核验和历史隐私扫描列为发布前待办。
