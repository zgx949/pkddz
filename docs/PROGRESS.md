# 进度记录

> 每完成一个任务追加一行。格式：任务 | 日期 | 改动文件 | 测试数 | 遗留问题

| 任务 | 日期 | 改动文件 | 测试数 | 遗留问题 |
|---|---|---|---|---|
| T-00 工程骨架 | 2026-11-27 | pyproject.toml, src/pkddz/**/__init__.py, cli.py, README.md, .gitignore, tests/test_layering.py | 10 | 首次 `uv sync` 网络超时，需 `UV_HTTP_TIMEOUT=300` |
| 编码规范落地 | 2026-11-27 | docs/06-coding-standards.md, pyproject.toml（ruff 严格配置）, tests/code_rules_checker.py, tests/test_code_rules.py, tests/test_layering.py（去双层循环） | 42 | D415/D403 因中文标点关闭；三目表达式全面禁止，如需放开须经架构师裁决 |
