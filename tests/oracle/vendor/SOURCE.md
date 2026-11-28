# DouZero 官方规则快照来源

- 上游：https://github.com/kwai/DouZero
- 固定 commit：`718a5c920bf3361e34178a38f3b80458e176b351`，版本 `1.1.0`。
- 许可证：Apache-2.0；`LICENSE` 保留上游原文，复制文件添加 SPDX/来源头。
- 以下路径均相对于本目录；每个原文件只添加 manifest 中记录的 header，
  其余字节不变。没有修改 import、函数或算法。

| 上游路径 | 本地路径 | 原始 SHA-256 | 本地 SHA-256（含新增头） |
| --- | --- | --- | --- |
| `douzero/env/game.py` | `douzero/env/game.py` | `09e76db9d90eb8dffbb747325fdd5ac86d7fc00873e6c862e3dd3dbadd4d0e96` | `921ee2c3242775941287796cceb7b6937edb2dc550962490cbffd227bc94ed7c` |
| `douzero/env/move_generator.py` | `douzero/env/move_generator.py` | `157cb79cccc89110b6b6c49700e4860bf09b287b5356811ea7a1f81552649685` | `7b2a11169b9c0820336cb38f1e76d5d46fdfbfe8a216dd1587b6b227cb88aedd` |
| `douzero/env/move_detector.py` | `douzero/env/move_detector.py` | `d1a264e4084138b870c5dbb31ce723347164047653b872737bd511eb10cc4cfe` | `902c0df1a2bdbbcb5f188340612e9e41aaac4fd23f096711feb916d01d3da802` |
| `douzero/env/move_selector.py` | `douzero/env/move_selector.py` | `40aa53c9284617a606d89168cc70fc9581ce66f6ced131dcfba3f4cf1df16c38` | `deb762dbd25944333c83f9001138ae77b216b650523fd65551aeea87b4dee3c6` |
| `douzero/env/utils.py` | `douzero/env/utils.py` | `c4dab1343fa9e189c0f66a24363c5fa80f5bc3f1517dc0e45ef419367be5d48c` | `f954f71d95870d54d2ab9bb757a8a5a249cc7154917492bce65635f6db86e983` |

两个空包入口为本项目新增，避免上游 env 入口自动导入训练环境：

- `douzero/__init__.py`：`4b37bac8d4607d3c30689fc37723d55c938e38a4ff2096db9c44caae10303b80`。
- `douzero/env/__init__.py`：`a20bb71b1866dfb1c967021da2d7a8f2f97a0aca50060f0c7748f7a930fd0c2a`。

许可证 SHA-256：`c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4`。

Q-010 仅豁免 `tests/oracle/vendor/douzero/` 的 format/lint/AST；
同级来源清单、第一方适配器与测试不在此豁免内。
所有 Python 文件（含空包入口）都由完整性测试核对，新增文件也会失败。
