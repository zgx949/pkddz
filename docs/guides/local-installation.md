# 本机安装、配置与迁移

首次依赖和三步启动见 [README](../../README.md)。
本指南补充持久安装和迁移细节，不维护第二份快速启动流程。

## 日常使用

已有安装运行 `./scripts/prepare-local.sh` 后执行 `./scripts/start-local.sh --check`。
`--new` 仅用于没有历史的全新安装；目标存在时拒绝，不能用它代替修复或迁移。
普通启动不安装依赖、不自动开局，也不发送模型/TTS 探测请求。
准备/启动按源码指纹构建，构建输出只进入该安装的 `web-dist/`。
查看检查提示后更新依赖，再重新准备；不要复用另一安装的旧构建指纹。

默认 home 为 `.local/pkddz/`。另一个独立安装可设置绝对路径 `PKDDZ_LOCAL_DIR`，
每次命令使用相同值；父目录需 0700，仓内仅允许忽略的 `.local/` 子树。
最终解析路径位于临时目录的长期安装会被拒绝。
manifest 相对路径按 manifest 所在目录解析，具体结构见 [架构](../ARCHITECTURE.md)。

## 凭据与语音

实际 key 放在受限私有文件；配置中仅保存文件引用和变量名。
`credentials/providers.env` 可包含 `DEEPSEEK_API_KEY`、`VOLCENGINE_TTS_API_KEY`；
`credentials/gateway.env` 使用下列变量名：

```dotenv
SUB2API_BASE_URL=https://gateway.example
# SUB2API_CODEX_API_KEY
# SUB2API_CLAUDE_API_KEY
# SUB2API_GEMINI_API_KEY
```

模板不包含真实值。gateway origin 必须是 HTTPS 根 origin，并与 key 保存在同一文件。
配置读取不执行 dotenv 内容、不搜索其他文件，也不从进程环境自动找 key。
旧 `{"env_file":"..."}` 网关引用继续有效，无需改写已有私有文件。
更换 origin 或模型需重新提交目标对应 key；空 key 只在目标和模型不变时保留。
显式选择的文件缺失或权限不符会拒绝启动；凭据文件 0600，凭据目录 0700。
PATH、Python/Node/npm、动态加载器和 shell 控制变量不能用作凭据选择变量。

全新安装可用 `--providers-env`、`--gateway-env` 引用已有受限文件；
将文件路径作为参数，绝不把 key 值作为参数。
启用云语音时，私有配置使用
`{"mode":"volcengine_seed3","env_file":"credentials/providers.env"}`。
Seed3 默认禁用；新安装 `wav_import` 列表为空。
动态 Arena 的本地 say 依赖 macOS 系统命令，其他平台需要显式可用的语音方案。
默认播放器静音；叫抢 WAV/BGM 是浏览器本地媒体，与云 TTS 分开。

## 旧预览的显式迁移

先由操作者关闭旧服务、调度器和所有写入者，确认已退出。
保存旧 manifest 和 referee token **文件路径**；在同一终端运行：

```bash
PREVIEW_MANIFEST=/absolute/path/to/preview/serve.json
PREVIEW_TOKEN_FILE=/absolute/path/to/preview/referee.token
./scripts/prepare-local.sh \
  --from-preview "$PREVIEW_MANIFEST" \
  --source-stopped \
  --referee-token-file "$PREVIEW_TOKEN_FILE"
./scripts/start-local.sh --check
./scripts/start-local.sh
```

上述路径是公开示例，替换为操作者自己的路径，不复制真实文件内容到 issue。
`--source-stopped` 是操作者声明，脚本还检查 runner/账本锁并持有 SQLite 写锁。
数据库通过 backup API 包含已提交 WAL，再执行 integrity_check；不能裸拷贝活跃库。
账本、journal、音频、覆盖、两条赛道和原预算/模型参数保留。
临时凭据与显式录音复制到持久 home，已有永久受限凭据保持固定引用。
旧前端 dist 不复制；新构建来自当前源码。
软链接、特殊文件、缺失账本、未停止写入或已存在目标会拒绝迁移。

迁移在隔离 staging 完成后发布；失败清理本次 staging，不改来源历史。
成功后保留旧预览作为人工回退依据，不能让两个服务同时消费同一局。
对账、未知费用和恢复必须基于持久事实，不通过删除数据库/账本消除错误。
