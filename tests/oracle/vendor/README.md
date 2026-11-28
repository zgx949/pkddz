# 官方 DouZero 最小规则快照

来源：https://github.com/kwai/DouZero

固定 commit：`718a5c920bf3361e34178a38f3b80458e176b351`，版本 `1.1.0`。
许可证：Apache-2.0，完整文本见 `LICENSE`；原文件无独立版权头，
每个复制文件仅增加统一许可证/来源注释，原始内容逐字节保留并用 SHA-256 校验。

复制 `douzero/env/{game,move_generator,move_detector,move_selector,utils}.py`；
两个 `__init__.py` 是本项目的空包入口，避免上游入口导入训练环境和 numpy。
不包含训练代码、权重或 torch/rlcard。运行在隔离子进程，PYTHONPATH 只指向本目录，
不修改测试进程的模块表、导入别名或 sys.path。

`manifest.json` 记录上游每个原文件 SHA-256 和完整 URL；
`test_source.py` 校验本地副本（去掉明确追加的许可证头后）和许可证。
