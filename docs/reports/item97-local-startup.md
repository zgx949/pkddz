# Item97：项目内本机配置与前台启动候选

基线：`main=d53b9b949ed366a77cdd576c47c9d696fbd6cfb1`，
tree `f6a73af3b28e2e74f3403b969779a66f7be439e7`。
工作区起始干净；另建 `item97-local-startup-candidate`，没有改 main、PROGRESS、
业务/音画源码、冻结协议、生产配置或真实运行数据。交付 commit/tree 随 worker 完成消息给出。
未启动/请求 8427，未停止现有服务，未运行真实迁移，未调用上游或自动开局。

## 逐路径变化

| 路径 | 变化 |
|---|---|
| `.gitignore` | 显式忽略项目根 `.local/`（原隐藏目录通配仍保留） |
| `README.md` | 一条启动命令、首次依赖、配置/构建/检查、现有私有凭据引用、停止态迁移和回退步骤 |
| `config/local.example.json` | 实际 ServeManifest schema 的无秘密模板；持久相对路径、双赛道、预算限制 off |
| `config/providers.env.example` | 只列 DeepSeek、Seed3 和三家网关变量名及权限/origin说明 |
| `scripts/start-local.sh` | 任意 cwd/空格路径可用的前台入口 |
| `scripts/prepare-local.sh` | 已有安装准备、显式新建/迁移入口 |
| `scripts/build-local.sh` | 当前源码到私有持久 dist 的构建入口 |
| `scripts/local-python.sh` | 解析 repo 根、0700/0600 umask、检查项目 Python extras，不自动安装 |
| `scripts/local_cli.py` | 参数约束、安装级互斥、原子发布初始化、端口占用拒绝、exec 原 serve CLI |
| `scripts/local_files.py` | 私有路径/文件检查、严格 JSON/schema、源内容指纹、拒绝临时运行路径 |
| `scripts/local_build.py` | npm 依赖锁身份检查、本地生产构建、源输入及产物双内容指纹 |
| `scripts/local_config.py` | 新空库/随机 token、显式私有凭据引用、无 provider 请求的检查 |
| `scripts/local_migrate.py` | 停止态锁检查、SQLite backup/integrity、历史目录与凭据路径迁移 |
| `tests/test_local_startup.py` | 16 项隔离安装/迁移/依赖/密钥/幂等验证；构建工具用 fixture 替身 |
| `tests/test_local_startup_http.py` | 真生产构建 + 独占离线端口的三页面、MP3/WAV/PNG、双导演赛道与关闭验证 |
| 本报告 | 脱敏交付证据与后续本机迁移计划 |

## 持久目录及行为

默认 home 为此 repo 的 `.local/pkddz/`；可用固定绝对 `PKDDZ_LOCAL_DIR` 隔离另一安装。
manifest 所有业务持久路径都以 home 为基点：`data/facts.sqlite`、
`data/arena-ledger.json`、`data/showmatch-journals/`、`data/audio/`、`data/overrides/`。
dist 固定为 `web-dist/`，不复用旧 `/tmp` dist 或默认 `web/dist`。
home/credentials 均检查0700，token/credential文件检查0600；新文件 umask077。
tracked 文件无真实凭据，命令行参数只接受路径/变量名，不接受 Key/token 值。

首次手动安装 `uv sync --extra server --extra llm` 和 `(cd web && npm ci)`。
普通启动不安装、更新或联网；输入/产物指纹变动才本地构建，失败不发布成功指纹。
缺 extras、Node/npm、node_modules、凭据或来源历史时给明确指导或安全静态错误。
配置检查只验证 schema/文件和选定变量，不构造云 provider、不探测上游/合成。
启动复用原 CLI，绝不传 `--start-games`；Ctrl+C 走原服务 drain/close。
端口占用只 bind 检查后拒绝，不扫描/杀进程；安装互斥锁跨 exec 保留。

新安装未配模型仅 Bot 可用；缺 Seed3 时明确禁用云语音，现有动态 Arena 使用本地 macOS say。
配置好 Seed3 后仍只在显式游戏/演出中合成。预算 off、现有费率/模型/网关准入逻辑未改。
迁移完整保留来源参数，包括 `arena` 和 `arena-showmatch-v1`，不改预算、不清账。

已只核对路径、权限与变量名：

- DeepSeek/Seed3：`/Users/lefthand/pkddz/.env`，0600，存在两项所需变量。
- 三家网关：`/Users/lefthand/.orca/pkddz-sub2api-r0m4al0v/credentials.env`，0600，
  存在 base URL 与三项 Key 变量；仅固定引用，不要求重新粘贴。

没有整份输出 manifest/.env，没有实际连通性或付费功能探测。
正常持久启动没有 `/tmp` 路径依赖；迁移源可在 `/tmp`，迁移后临时凭据/录音落私有目录。
初始化 staging 和 TTS 的临时工作文件都在持久父目录内，不依赖旧预览目录。

## 验证证据

最终运行：

```bash
.venv/bin/python -m pytest tests/test_local_startup.py \
  tests/test_local_startup_http.py tests/test_code_rules.py tests/test_layering.py
# 59 passed in 69.70s，退出0；其中本任务17项，既有规范/分层42项
.venv/bin/ruff format --check
# 601 files already formatted，退出0
.venv/bin/ruff check
# All checks passed，退出0
.venv/bin/python -m mypy src
# Success: no issues found in 214 source files，退出0
sh -n scripts/start-local.sh scripts/prepare-local.sh \
  scripts/build-local.sh scripts/local-python.sh
git diff --check
# 均退出0
```

本工作区依赖准备实际使用 `uv sync --offline --extra server --extra llm` 和
`npm ci --offline --no-audit --no-fund`，均退出0；没有修改 lockfile。
生产构建包含 `tsc --noEmit` 和 Vite，退出0；只出现既有大 chunk 提示。
没有跑全仓 Python 功能测试、前端 Vitest 或真实模型测试，符合本次冻结源码/聚焦验证范围。

本任务验证细项：任意 cwd `/`、带空格 repo/home；缺 Python/前端依赖、旧依赖身份；
反复 prepare/check 保持 DB/token/账本/journal 字节；重复初始化拒绝；前端源改变/资产丢失重建；
端口占用不动旧服务/数据；跨 exec 第二实例拒绝；Seed3 缺 Key 清晰报错；五家合成凭据检查不泄漏；
SQLite WAL 事实通过 backup 保留，账本/journal/音频/token 内容不变；SQLite写锁、runner锁、
ledger锁占用时不发布目标并清理本次 staging。

HTTP fixture 的端口由内核临时分配并断言不是8427；使用无云凭据 Bot，代理出口设为不可用本机端口。
三页面200；MP3 audio/mpeg、PNG image/png、WAV audio/wav 字节一致；启动后裁判局列表为空；
两赛道枚举、各自 Bot 建局/停止、叫抢归档和双 track 持久事实均通过。
结束只向自己创建的进程发 SIGINT，并确认 `Application shutdown complete`，移除自身fixture目录。
早期 HTTP 测试对旧 API 响应封套和 SIGINT 返回码的断言写错，已按冻结协议修正测试，未改产品协议。

四处进程执行有逐文件单项、带原因的安全 lint 豁免，待独审一并复核：
`local_build.py:S603`、`local_cli.py:S606`、两个测试文件各 `S603`。
它们使用固定 argv/安装解释器，不启 shell，不接受凭据值；未修改全局 lint 配置。

## 最短启动与最终本机迁移计划

准备好的安装：`./scripts/start-local.sh`；检查：`./scripts/start-local.sh --check`。
新空安装：先安装依赖，再 `./scripts/prepare-local.sh --new`；已有真实历史不能选此路径。

最终集成阶段（本阶段未执行）：

1. 协调者对精确 commit/tree 独审并串行合入；在最终检出目录准备依赖与当前前端源码。
2. 记录旧 manifest `/tmp/pkddz-preview-deploy-20261130/serve-preview-v2-s3.json`
   和旧服务实际使用的 referee token 文件路径；只传路径，核其0600。不输出秘密。
3. 由获授权操作者停止旧服务/调度器及所有写者，确认退出和端口释放；不杀无关进程。
4. 确认目标 `.local/pkddz` 尚不存在；若已存在，暂停查明来源，不删/覆盖来“重试”。
5. 执行 README 的 `prepare-local.sh --from-preview ... --source-stopped
   --referee-token-file ...`。脚本先锁runner/账本，再持BEGIN IMMEDIATE完成backup及sidecar复制，
   integrity_check、完整构建与schema/resource校验后原子发布目标。
6. 比对迁移前后事实数量/最后seq、账本金额、journal数量/内容、缓存与token身份，
   确认所有 runtime 路径永久化；`--check` 不发请求。失败时目标不发布，来源历史保留。
7. 显式前台启动同源8427，人工验三页面/双赛道；不自动开局或恢复付费。
   成功后保留旧来源作人工回退证据，避免新旧服务同时消费同一份局。
8. 迁移命令再次执行会拒绝现存目标；正常重启只复用迁移结果，绝不重复覆盖历史。

SQLite写锁/runner/ledger锁能验证合作写者的停止；对其他绕过这些锁的文件写入者，
仍须操作者的显式停止确认，脚本不根据“等了一会儿”推断已停止。
