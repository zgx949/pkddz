# 进度记录

> 每完成一个任务追加一行。格式：任务 | 日期 | 改动文件 | 测试数 | 遗留问题

| 任务 | 日期 | 改动文件 | 测试数 | 遗留问题 |
|---|---|---|---|---|
| T-00 工程骨架 | 2026-11-27 | pyproject.toml, src/pkddz/**/__init__.py, cli.py, README.md, .gitignore, tests/test_layering.py | 10 | 首次 `uv sync` 网络超时，需 `UV_HTTP_TIMEOUT=300` |
| 编码规范落地 | 2026-11-27 | docs/06-coding-standards.md, pyproject.toml（ruff 严格配置）, tests/code_rules_checker.py, tests/test_code_rules.py, tests/test_layering.py（去双层循环） | 42 | D415/D403 因中文标点关闭；三目表达式全面禁止，如需放开须经架构师裁决 |
| T-01 牌面与编码 | 2026-11-27 | src/pkddz/core/cards.py, src/pkddz/core/__init__.py, tests/core/test_cards.py, docs/PROGRESS.md | 新增 147；全量 189 | 无；格式、ruff、mypy、pytest 全通过，cards.py 行覆盖率 100% |
| T-01 牌面与编码复验 | 2026-11-27 | docs/reports/t01-acceptance.md, docs/PROGRESS.md（复用 main 的既有实现和测试） | T-01 147；全量 189；本次未新增 | 无阻塞；完整格式检查、ruff、mypy、pytest 全通过，cards.py 行覆盖率 100%；05-interfaces.md 未改动 |
