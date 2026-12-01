# Item97：935 独审 R1–R4 最小追加修复

本次从原候选 `935556787aa5e4ae8b59c040f666385ee8d59cb9`
（tree `1b08b1d08c0736bfbf0b00129d7588ba68cefe06`）继续，
分支仍为 `item97-local-startup-candidate`；普通追加提交，不改写或替换原候选。
精确新 SHA/tree/clean 随完成消息和本机 delivery receipt 提交，避免报告自引用。

已完整阅读独审 `review.md` 和 `receipt.json`：
`/Users/lefthand/.orca/reviews/item97-9355567-independent/`。
保留其 reject 结论、完成记录与限制；没有执行 `probes.py`、`extra_probes.py` 或任何受限探针。
原报告的额外 HTTP 就绪超时仍是未完成证据，不改记为成功或环境故障。

## 修复与普通 fixture 前后证据

| 问题 | 最小修复 | 安全验证与结果 |
|---|---|---|
| R1 / P1 | `local_home()` 先解析 `..`/父链接；实际目标在 repo 内时只接受 `.local/` 子树，在任何 mkdir/锁/初始化前拒绝其他仓内目录；仓外路径继续支持 | 首红：普通仓内 home 未抛错；修复后拒绝且父目录未创建，父链接归一化不能绕过；`.local`/仓外合法路径选择通过 |
| R2 / P2 | 启动边界改用纯只读 presence 检查，移除三个会发布 `os.environ` 的 `read_credential` 调用；0600 单链接常规文件用 NOFOLLOW fd/fstat 读取；选择名拒绝解释器、加载器、shell、路径/临时目录及本启动器等控制变量/命名空间 | 首红：普通 `ITEM97_REVIEW_SENTINEL=ordinary-review-sentinel` 使 ambient 变化；修复后 DeepSeek/Seed3 自定义普通变量检查均保持整个 ambient 不变；PATH/NODE_OPTIONS/PYTHONPATH/DYLD_INSERT_LIBRARIES 只静态校验名字并拒绝，未赋执行值或启动相应行为 |
| R3 / P2 | 共享 `temporary_path()` 对绝对路径的最终解析目标判定，迁移和最终持久配置检查使用同一规则；迁移沿用原复制逻辑，把临时目标落入永久 `credentials/` | 首红：永久外观父链接指向 `/private/tmp` 却未识别；修复后识别，注释文件迁移为 `credentials/providers.env`，删除自建临时源后 `--check` 仍通过；最终资源父链接指向临时目录明确拒绝 |
| R4 / P2 | `check()` 明确要求 `model.web_dist.resolve() == (home / "web-dist").resolve()`，位于资源/凭据检查与构建/端口/exec 之前；不扩展可配置构建目标 | 首红：把 manifest 指向另一普通 fixture dist 后 `--check` 仍退出0；修复后退出1，实际启动使用的 `check(resources=False)` 同样拒绝；这是完成的配置检查复现，没有宣称复现了旧 HTTP 请求 |

首红是新建的四项普通回归，在尚未修改产品脚本的 935 上亲跑：**4 failed in 5.57s**。
没有生成真实凭据、进行控制环境执行、模拟秘密外传或修改旧断言；R1 首红只调用路径选择，
R2 只有普通哨兵，R3 只有普通注释文件，R4 只运行配置检查。
首红全文保留在本工作区 `.local/item97-r1-r4-evidence/first-red.log`，散列见修复收据。

另在独立临时 Git fixture 中复制原 `.gitignore`，只创建普通注释占位文件、不调用初始化：
`git check-ignore --no-index .local/home/credentials/providers.env` 退出0，
`ordinary/home/credentials/providers.env` 退出1；R1 现在在写前拒绝后一类路径。
fixture Git 仓库已精确删除，结果保留在 `git-ignore.json`。

## 相对 935 的净路径与冻结范围

仅六路径：

- `scripts/local_files.py`：R1、R3，共享只读凭据 fd 边界。
- `scripts/local_config.py`：R2、R4。
- `tests/test_local_startup_review.py`：新增13项定向回归，复用原安全 fixture。
- `README.md`：说明仓内 home 限制、控制变量选择限制、解析后临时路径与固定 dist。
- 本报告及 `item97-local-startup-r1-r4.json`：修复、验证与冻结收据。

`src/`、`web/`、配置模板、`.gitignore`、pyproject/lockfiles、全部 shell 入口、
`local_build.py`、`local_cli.py`、`local_migrate.py`、两个原测试文件及原候选报告均与935逐字一致。
没有改 SDK 公共 guard、产品业务、音画、预算/网关语义、main、PROGRESS 或 QUESTIONS。
没有读取真实凭据/生产 manifest、操作8427、停止他人进程、迁移真实历史、收费或自动开局。
原迁移 backup/锁/历史保留策略不变，真实本机迁移仍待授权集成阶段执行。

## 最终检查

```bash
/usr/bin/sandbox-exec \
  -f /Users/lefthand/.orca/reviews/item97-9355567-independent/offline.sb \
  .venv/bin/python -m pytest tests/test_local_startup.py \
  tests/test_local_startup_http.py tests/test_local_startup_review.py \
  tests/test_code_rules.py tests/test_layering.py
# 72 passed in 90.74s，退出0：原59项 + 新13项
.venv/bin/ruff check
# All checks passed，退出0
.venv/bin/ruff format --check
# 603 files already formatted，退出0
.venv/bin/python -m mypy src
# 214 source files 无错误，退出0
sh -n scripts/start-local.sh scripts/prepare-local.sh \
  scripts/build-local.sh scripts/local-python.sh
git diff --check
# 均退出0
```

测试运行继承审查已验证的 OS 策略：deny network-outbound，仅放行 localhost；策略内容散列
`cf35cca89f2e1b677995e788c0fe365bf627c641f260a3e4ea80cbde31a0c60e`。
未用上游请求来测试限制；本次生产 HTTP 只运行原有测试，包含真实 TypeScript/Vite 构建、
自选非8427端口、三页面/MP3/WAV/立绘/双导演赛道及关闭，全部通过。
未执行全仓 Python 功能测试、前端 Vitest、实际 provider/音频设备或真实迁移。
自建临时注释源、Git fixture 和测试服务/目录均清理；只保留忽略型依赖与本次证据。

## 四处原进程 lint 豁免与环境规则

本次未新增执行点或全局/行内 lint 豁免，原四文件及其执行语句保持935原样，仍待架构师批准：

| 位置 | 所选固定 argv / 环境规则 |
|---|---|
| `local_build.py` / S603 | 调用者原 PATH 解析出的 npm；固定 `run build -- --outDir home/web-dist --emptyOutDir`，cwd 为本 repo/web；不拼输入 shell，npm 正常执行冻结 package script。启动检查现不发布凭据环境，控制变量选择先拒绝，因此解析 npm 和构建不会受凭据值改写 |
| `local_cli.py` / S606 | `sys.executable -m pkddz.server.serve HOME/serve.json --referee-token-file HOME/credentials/referee.token --port PORT`；只传路径/端口，不传值；exec 继承调用者原环境，检查阶段无 credential mutation |
| 原 unit 测试 / S603 | 自建 fixture 的 `scripts/SCRIPT` 加固定测试路径/非秘密参数；原环境副本移除 home override，并添加 fixture fake-npm 的 PATH 前缀；代码与断言冻结 |
| 原 HTTP 测试 / S603 | 本 repo 的固定 launcher 路径和自有 home/port 参数；环境副本只设 fixture home、本机不可用代理及 loopback例外；再由 sandbox OS 策略限制出站；代码与断言冻结 |

本启动器未将调用者环境改造成 hermetic allowlist：调用者主动提供的合法环境继续保留，
修复的是凭据选择对后续执行环境的污染。正式 serve 仍按冻结契约在自己的进程中发布正常
自定义 Key 变量给 SDK；执行控制名已在本启动边界拒绝。直接绕过脚本运行 serve 的行为未改。

最短启动仍是已准备安装中的 `./scripts/start-local.sh`；最终精确提交需原审定向复核后，
再由协调者串行合入并安排停止态真实迁移，本次不执行这些后续操作。
