# pkddz — AI 斗地主 3D 擂台

让主流大模型同台打斗地主：真实对局、自动统计、3D 角色演出、全知裁判视角、可编辑回放。

## 本机启动（同源 8427）

准备完成后，只需在项目根目录执行：

```bash
./scripts/start-local.sh
```

前台服务提供 `http://127.0.0.1:8427/`（经典/欢乐叫抢）、`/stage` 和
`/director`。用 **Ctrl+C** 关闭；关闭不会清账或删除历史。端口已占用时友好拒绝，
不会杀已有进程。临时换端口用 `./scripts/start-local.sh --port 18427`。
脚本从自身位置解析仓库根目录，因此也可在任意 cwd 用脚本的绝对路径执行，含空格路径须加引号。

### 首次依赖与准备

需要 Python ≥3.12、uv、Node `^20.19.0 || ^22.12.0 || >=24.0.0` 与 npm。
在**此检出目录**先安装一次依赖（这一步可能联网）：

```bash
uv sync --extra server --extra llm
(cd web && npm ci)
```

已有旧预览历史者先看下面的迁移步骤，**不要用 `--new` 代替迁移**。
确定要创建全新空历史时执行：

```bash
./scripts/prepare-local.sh --new
./scripts/start-local.sh --check
./scripts/start-local.sh
```

`--new` 一次性生成 `.local/pkddz/serve.json`、空数据库和随机裁判 token；目标已存在就拒绝，
不会覆盖已有数据。之后 `./scripts/prepare-local.sh` 只准备构建并校验已有配置，
`./scripts/start-local.sh --check` 只检查配置、文件、依赖身份与构建状态，
不监听、不请求上游、不合成语音、不恢复或创建对局。实际启动也不带 `--start-games`，
只有用户在页面中显式开局后才可能调用已配置的付费模型/Seed3。

普通重启不执行 `uv sync`、`npm ci` 或联网更新。前端构建从当前 `web/` 输入计算内容指纹，
缺失或输入变化时执行本地 `npm run build`（含 TypeScript 检查），不会假设旧 `web/dist`
是最新的。手动准备构建用 `./scripts/build-local.sh`；依赖版本变动后先重新执行上述安装命令。

### 本机配置和凭据

提交内的 [配置模板](config/local.example.json) 与 [变量名说明](config/providers.env.example)
没有 Key/token。实际配置及所有运行数据默认固定在被 Git 忽略的 `.local/pkddz/`：

| 路径 | 用途 |
|---|---|
| `serve.json` | 按实际 `ServeManifest` schema 校验的私有配置；相对路径以它所在目录为基点 |
| `credentials/` | 0700；`referee.token`、`providers.env`、可选 `gateway.env` 文件为 0600 |
| `data/facts.sqlite` | 持久事实库，运行时 WAL/SHM 与 runner lock 同目录 |
| `data/arena-ledger.json` | 原有费用账本与锁，不重置；预算限制保持 off，两个导演赛道共用原语义 |
| `data/showmatch-journals/` | 欢乐叫抢归档与 Agent journal |
| `data/audio/`、`data/overrides/` | 持久音频缓存与导演覆盖 |
| `web-dist/`、`frontend.sha256` | 当前源代码的生产构建及其内容指纹 |

新安装未配置 DeepSeek/网关时，只提供 Bot，页面不会伪装模型已接通。
Seed3 未配置时明确禁用云语音；模板使用空 `wav_import`，现有动态 Arena 在 macOS 上
沿用本地 `say`，其他平台应显式配置可用的 TTS。启动检查只报告配置状态，未做真实连通性探测。
网关保留 `openai`、`claude`、`gemini` 三家入口，模型与网关费用语义由现有服务决定。

已有受限凭据可直接引用，无需重复粘贴。仅全新初始化时可选：

```bash
./scripts/prepare-local.sh --new \
  --providers-env /absolute/path/to/providers.env \
  --gateway-env /absolute/path/to/gateway.env
```

这里第一个文件须为 0600，可含 `DEEPSEEK_API_KEY`、`VOLCENGINE_TTS_API_KEY`；第二个须为
0700 目录中的 0600 文件，可含 `SUB2API_BASE_URL`、`SUB2API_CODEX_API_KEY`、
`SUB2API_CLAUDE_API_KEY`、`SUB2API_GEMINI_API_KEY`。以上路径仅为示例，脚本不会打印内容或
把值放进命令行。网关 origin 从同一份私有文件的 `SUB2API_BASE_URL` 读取并与其中的 key
绑定，例如 `https://gateway.example`；仅接受 HTTPS 根 origin（路径为空或 `/`），
禁止用户名、密码、query、fragment 和 HTTP。无显式网关配置时为未配置状态，
不读取环境或搜索文件。旧 `{"env_file":"..."}` 格式无需迁移；改供应商目标或模型须提供
该目标的新 key，空 key 仅在目标与模型均未变化时保留原凭据。
如显式选中的文件不存在或权限不符，检查给出指引并拒绝启动。

已有安装修改 `.local/pkddz/serve.json`：`arena.env_file` 指向 DeepSeek 文件，
`arena.gateway.env_file` 指向网关文件；启用 Seed3 时将 `tts` 设为
`{"mode":"volcengine_seed3","env_file":"credentials/providers.env"}`，实际 Key 仅写入私有文件。
不要把 Key 写入 JSON、命令行、tracked 模板或提交。裁判页认证读取本机
`credentials/referee.token`（必要时在本机编辑器打开），脚本不输出 token。

可用绝对路径环境变量 `PKDDZ_LOCAL_DIR` 为另一独立安装指定私有目录，父目录须为 0700；
每次命令都须使用同一个值。路径先解析父链接与 `..`；仓内仅允许被忽略的 `.local/`
子树，其他仓内路径在写文件前拒绝，仓外仍可用。默认无此变量即可。
本机启动器固定要求配置的 `web_dist` 解析后等于该安装的 `home/web-dist`，不接受另指旧包。
凭据检查只读私有文件，不修改环境；自定义 Key 变量名可用，但 PATH、PYTHON/NODE/NPM、
动态加载器、shell 等执行控制变量/命名空间不能用作凭据选择，构建与 exec 保留调用者原环境。
正常持久启动不依赖 `/tmp`，若配置的最终解析目标还指向 `/tmp` 或 `/private/tmp`
（包括父目录别名）会拒绝，要求先迁移；迁移会把此类临时凭据复制进永久 home。

### 从旧预览一次性迁移（停止态、显式操作）

旧数据库、账本、journal 和音频缓存都是历史。迁移前先由其拥有者关闭旧服务、调度器与所有
写入者，确认进程已退出且端口释放，再执行以下命令。**本候选实现阶段只用 fixture 演练，
没有迁移或停止正在运行的真实服务。最终本机迁移须在审查及集成授权后执行。**

在同一个终端设置旧配置及旧 referee token **文件路径**（不是 token 值）；下面第一行是
本机已知旧预览配置，第二行须替换为旧服务实际使用的私有 token 文件路径：

```bash
PREVIEW_MANIFEST=/tmp/pkddz-preview/serve-preview.json
PREVIEW_TOKEN_FILE=/absolute/path/to/old/referee.token
./scripts/prepare-local.sh \
  --from-preview "$PREVIEW_MANIFEST" \
  --source-stopped \
  --referee-token-file "$PREVIEW_TOKEN_FILE"
./scripts/start-local.sh --check
./scripts/start-local.sh
```

`--source-stopped` 是操作者对所有写入者已停止的声明；脚本还核验已存在的 runner/账本锁，
并持有 SQLite `BEGIN IMMEDIATE` 排除写者，整个快照期间保持这些锁。数据库用 SQLite
**backup API**（包含 WAL 中已提交内容）复制并做 `integrity_check`，绝不裸拷贝活跃 SQLite。
原账本、journal、缓存和覆盖文件保留内容复制，所有云模型/TTS 参数及预算配置保持来源值；
两条赛道 `arena`、`arena-showmatch-v1` 都保留。相对路径先按旧 manifest 解析，再改写为新持久路径；
旧 dist 不复制，始终从当前源码构建。临时凭据和显式录音复制进新私有目录，已有永久受限凭据
保持固定引用，裁判身份保留。软链接、特殊文件、缺失账本或仍被占用的来源拒绝迁移。

迁移在 `.local/` 下的隔离 staging 完成全部构建与校验后才发布；失败清理本次 staging，
不改写来源历史。目标存在时始终拒绝再次初始化，不做覆盖、自动续迁或自动清账。
成功后重复运行 `prepare-local.sh`、`--check` 和普通启动均复用同一份历史；保留旧预览目录
作为人工回退依据，不让新旧服务同时消费同一局。启动检查和迁移检查都不会发起收费请求。

聚焦验证（合成凭据/临时 fixture，HTTP 测试自动选择独占端口并关闭自己的服务）：

```bash
.venv/bin/python -m pytest tests/test_local_startup.py tests/test_local_startup_http.py
.venv/bin/ruff check scripts tests/test_local_startup*.py
```

## 文档

| 文档 | 内容 |
|---|---|
| [01 架构评审](docs/01-architecture-review.md) | 对原方案的评审结论与修订项 R1–R7 |
| [02 需求规格](docs/02-requirements.md) | 功能/非功能需求与验收标准 |
| [03 架构设计](docs/03-architecture.md) | 分层、目录、事件溯源、数据模型、时序 |
| [04 实施计划](docs/04-implementation-plan.md) | 任务 T-00 ~ T-37 与协作规则 |
| [05 接口契约](docs/05-interfaces.md) | 事件、工具、HTTP/WS、时间轴、配置格式 |
| [06 编码规范](docs/06-coding-standards.md) | 设计原则、分包与跨包调用、lint 与自定义规则（强制执行） |
| [PROGRESS](docs/PROGRESS.md) / [QUESTIONS](docs/QUESTIONS.md) | 进度记录 / 待裁决问题 |

## 开发

```bash
uv sync                 # 安装依赖（含 dev 组）
uv run pytest           # 默认跳过 live / slow / perf
uv run ruff format --check
uv run ruff check
uv run mypy src
uv run pkddz --help
```

可选依赖：`uv sync --extra server --extra llm`。网络慢时加 `UV_HTTP_TIMEOUT=300`。

## 约定

- 依赖方向：`core ← engine ← {tournament, agents, show, stats} ← server`，由 `tests/test_layering.py` 强制。
- 编码规范见 `docs/06-coding-standards.md`；禁止嵌套循环、三目表达式、深层嵌套、超长函数/文件、跨包私有导入与循环依赖，由 `tests/test_code_rules.py` 强制。
- 密钥只放 `.env`（已被 gitignore），日志与导出统一脱敏。
- 编码 agent 一次只做一个任务，规则见 `docs/04-implementation-plan.md` §1。
