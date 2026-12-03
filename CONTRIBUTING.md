# 贡献指南

感谢参与 PKDDZ。请先阅读 [README](README.md)、[架构](docs/ARCHITECTURE.md) 与
[编码规范](docs/reference/coding-standards.md)，再选择一个可独立验证的修改。

## 开发环境

需要 Python ≥3.12、uv、Node 20.19+（20.x）/22.12+（22.x）/24+ 和 npm。

```bash
uv sync --extra server --extra llm
npm --prefix web ci
```

默认验证使用 Bot、合成凭据与 mock HTTP，无需真实模型 key。
只做代码验证不需要初始化私有安装。启动体验按 README 三步执行，已有安装不加 `--new`。
实际 token、配置、数据库与缓存留在忽略的 `.local/`；模板只放变量名和公开示例。

## 修改落点

- Python 领域实现：`src/pkddz/`；领域镜像测试：`tests/`。
- 前端生产实现：`web/src/`；自动测试与输入：`web/tests/`。
- 浏览器手工场景：`web/fixtures/`；契约工具：`web/scripts/`。
- 架构只维护 `docs/ARCHITECTURE.md`；字段规范在 `docs/reference/`，操作步骤在 `docs/guides/`。
- 素材来源登记到 [CREDITS](assets/CREDITS.md)，新增媒体先确认再分发许可。

## 分层与代码规则

一级依赖允许集以 [架构依赖表](docs/ARCHITECTURE.md#一级依赖允许集) 和
`tests/test_layering.py::ALLOWED` 为准；跨一级包只使用公开接口，不反向依赖、访问私有名或制造循环。
基础 CLI 不能因帮助命令导入可选服务/LLM SDK。
前端 `shared` 不依赖 feature，`timeline` 保持纯求值；`api` 不依赖页面/控件/牌桌/导演/舞台。
所有下层不能反向导入 `pages`，本地导入规范化后必须留在 `src/`。
完整规则由 `web/tests/architecture/import-boundaries.ts` 执行，不能通过路径变体绕过。

自有 Python 业务函数至多 **40 行**（不含 docstring），文件至多 **400 行**。
禁止嵌套循环、三目表达式、深层嵌套、跨包私有访问和循环 import；拆分应对应职责。
Ruff、mypy 与自定义 AST 守护共同执行，勿新增豁免或跳过失败用例来通过检查。
仅固定上游 oracle 快照保留既有第三方规则边界。

## 验证与生成契约

```bash
uv run ruff check src tests web/scripts
uv run ruff format --check src tests
uv run mypy src
uv run pytest -m "not live and not slow and not perf"
uv run pytest tests/test_layering.py tests/test_code_rules.py tests/test_backend_layout.py

npm --prefix web run typecheck
npm --prefix web test -- --run
npm --prefix web run gen:types -- --check
node web/scripts/check-projections.mjs
npm --prefix web run build
```

默认套件排除 `live`、`slow`、`perf`；真实付费调用必须单独获得授权。
launcher 测试使用隔离私有目录与独占测试端口，清理自己创建的进程和文件。
不使用已有服务作为测试靶点，也不重置真实账本。

需要重新生成时运行 `npm --prefix web run gen:types`，审阅 shared 下三份产物的整体 diff。
`docs/schemas/wire-v0.6.schema.json` 是冻结机器源，不能手工改生成类型掩盖契约冲突。
字段变化先明确兼容性及规范来源，再修改生产实现、生成器与必要测试。

## 提交与 PR

使用普通主题分支和聚焦提交，标题说明具体行为与模块。
PR 描述问题触发方式、修改后行为、实际运行的验证及未覆盖边界。

- [ ] 实现和测试落在对应领域；依赖守护及相关离线测试通过。
- [ ] 修改文档链接有效；契约生成检查无意外漂移。
- [ ] 不含 token/key、个人路径、私有网关、配置或数据库。
- [ ] 媒体/第三方来源及许可可核对，受保护快照未意外变化。
- [ ] 不把未运行的真实 API、录制或性能场景写成已验收。

安全问题请按 [SECURITY](SECURITY.md) 处理，勿在公开 PR 粘贴敏感复现数据。
