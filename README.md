# pkddz — AI 斗地主 3D 擂台

让主流大模型同台打斗地主：真实对局、自动统计、3D 角色演出、全知裁判视角、可编辑回放。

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
