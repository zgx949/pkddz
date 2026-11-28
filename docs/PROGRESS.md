# 进度记录

> 每完成一个任务追加一行。格式：任务 | 日期 | 改动文件 | 测试数 | 遗留问题

| 任务 | 日期 | 改动文件 | 测试数 | 遗留问题 |
|---|---|---|---|---|
| T-00 工程骨架 | 2026-11-27 | pyproject.toml, src/pkddz/**/__init__.py, cli.py, README.md, .gitignore, tests/test_layering.py | 10 | 首次 `uv sync` 网络超时，需 `UV_HTTP_TIMEOUT=300` |
| 编码规范落地 | 2026-11-27 | docs/06-coding-standards.md, pyproject.toml（ruff 严格配置）, tests/code_rules_checker.py, tests/test_code_rules.py, tests/test_layering.py（去双层循环） | 42 | D415/D403 因中文标点关闭；三目表达式全面禁止，如需放开须经架构师裁决 |
| T-01 牌面与编码 | 2026-11-27 | src/pkddz/core/cards.py, src/pkddz/core/__init__.py, tests/core/test_cards.py, docs/PROGRESS.md | 新增 147；全量 189 | 无；格式、ruff、mypy、pytest 全通过，cards.py 行覆盖率 100% |
| T-02 牌型识别 | 2026-11-27 | src/pkddz/core/{patterns,rules_config,__init__}.py, tests/core/test_patterns*.py, tests/core/test_rules_config.py, docs/QUESTIONS.md, docs/PROGRESS.md | 新增 263；全量 452；表驱动 ≥80 | T-02 无遗留；四项检查通过，patterns.py 行覆盖率 99%；Q-004/Q-005 A 已执行，Q-002/Q-003 B 待独立 T-01 修订 |
| T-01 解析契约 v0.2 修订（Q-002/Q-003） | 2026-11-27 | src/pkddz/core/cards.py, tests/core/test_cards.py, docs/05-interfaces.md（仅 §1 及版本）, docs/QUESTIONS.md, docs/PROGRESS.md, docs/reports/t01-acceptance.md | 新增 83；T-01 230；全量 535 | Q-002/Q-003 B 已执行；三种分隔符及完整 token 边界同步 v0.2；四项检查通过，cards.py 行覆盖率 100%；无新增接口问题 |
| 实施流程与逐任务验收补齐（非 T 任务实现） | 2026-11-27 | docs/04-implementation-plan.md, docs/PROGRESS.md | 新增 0；全量 535 | 四项检查退出码均 0；补分支/本地合入/远端 PR 边界、既有派工来源、T-00～T-37 专属验收与 T-05/T-34～T-37 测试细则；已完成仍为 T-00/T-01/T-02，T-03～T-37 未实现；Q-001 原裁决及 05 不变；PASS 建议已评估并按协调者答复保留兼容 Ruff 的 auto() |
| T-03 压制关系 | 2026-11-28 | src/pkddz/core/{compare,__init__}.py, tests/core/test_compare.py, docs/PROGRESS.md | 新增及专属 245；全量 780；跳过 0 | 无；专属验收及四项检查退出码均 0；同型同长严格比较主点数、带牌无关、炸弹与王炸双向关系通过；沿用非 PASS 参数前提，05 及 T-01/T-02 实现不变 |
| T-04 合法动作生成与固定排序 | 2026-11-28 | src/pkddz/core/{movegen,__init__}.py, tests/core/{test_movegen,test_perf}.py, docs/reports/t04.md, docs/PROGRESS.md | 新增及专属 304；全量 1084；默认排除 perf 60，独立运行 60 通过；跳过 0 | 无；已审实现 4e91f72，专属及四项检查退出码均 0；10 种 20 张压力手牌 ×2 配置 ×3 首出/应手条件 ×20 次，完整调用峰值 6.551ms ≤50ms；规范分类去重、固定排序、全部开关及 Q-004/Q-005 边界通过，冻结接口不变 |
