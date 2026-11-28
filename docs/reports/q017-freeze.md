# Q-017 / item10 中央文档冻结交付（2026-11-28）

以下为原审 `1ec21a44cc88b6b6797c04f0175c62e2fd1c8e93` 的首次交付事实；本轮合入记录在末尾。

- 分支 `guoxiang/central-q017-freeze`；新工作区初始干净，基于并对齐 main
  `8fbd4f7d3addc5a5df593e56a479c45802b0ef53`；精确交付 SHA 见本次 worker_done，避免自引用。
- 批准来源：Gemini `msg_57070fea478a`（答复请求 `msg_902d753afafc`）A 仅许可
  05 v0.4 / Q-017 字段冻结；B/C/D 仅技术认可下列队列。架构师只读核查，未亲跑测试。
- 范围仅 `docs/05-interfaces.md`、`docs/QUESTIONS.md`、本报告。05 仅标题和 §5 原 overlay
  条目扩展；独立逐字节核对 §1–4/§6–7、其它轨道/overrides、既有 QUESTIONS 裁决保持。
  02/03/04/06、业务/测试/config、PROGRESS 未改；没有复活旧分支/dispatch。
- 示例：2 份可解析完整 JSON、9 个八字段快照；主轨 8 段连续覆盖 0–6400ms，另含零时长
  CREATED 特例。既有 Event 类型 + apply 核对全部主轨快照，54 个唯一物理牌、20/17/17
  发牌及文本 len 均符；王炸沿用 Q-004 的 rank 14，修正原时码空隙和手牌数量。
- 仓库外独立脚本核对六个 GameStatus.value、字段/类型/空值、WireMove/classify、正式分、
  首尾连续与 12802 个半毫秒取样点的正反 seek；单/双 PASS、暂停空值保留、正常终局出空手
  和判负保留探针通过，四类编辑后边界重算探针通过。这是文档不变式核验，不是 T-25 实现验收。

| 实跑检查（提交前及最终 rebase 后复验） | 结果 |
|---|---|
| `uv run ruff format --check` | exit 0；初查 136 文件，含本报告复验 137 文件 |
| `uv run ruff check` | exit 0 |
| `uv run mypy src` | exit 0；45 源文件 |
| `uv run pytest` | exit 0；2121 passed / 61 deselected / 0 skipped |
| 示例/保护范围脚本、`git diff --check` | exit 0 |

| 已批准但本报告基线尚未合入的队列 | 架构师核对的精确目标 |
|---|---|
| 1. T-12 | `4d50718c1e0f6bafea25f4de2d6696fc219d079c` |
| 2. T-19 | `6c69e06d9b6f0c51e74013d476dfc52d8fc62b55` |
| 3. T-20 | `2f4097264735a347384b41f25d14506bbdb53b9c` |

T-20 后续 T-15 必须显式检查 cost_complete 并 fail-closed，未知 usage 不当已知零费用；
T-20 对齐含 T-12/T-19 的 main 后及合后须补 budget 三组与 bots/recovery 兼容验证，见 Q-014。
本 worker 无 main 租约，不合 main/push/PR；交付干净分支待精确文档核对，后续合入另授。
T-25 须等本批准文档落盘后实现标准出口、真实验收、独立审查和架构把关；本次不宣称代码完成或获准合入。

## 本轮唯一租约下的对齐与合入记录

- 协调者精确只读核对原审通过；批准仍为上述 Gemini 消息 A，架构师未亲跑测试。
  实际最新 main `a615adbcab68cce58f05ea3ef10015adae0b9182` 与本工作区开始均干净。
- 三笔原审提交等价 rebase 为 `b236b39`、`4840b1a`、`a7e0950`，range-diff 全为 `=`；
  重放 tip `a7e0950470006a648928592ff3783b27a16e5b65` 的原三文档与原审逐字节相同。
  05 blob 始终为 `672f3b08abb89bc62b8a2985274ae551bc36aa73`，字段/示例均不追加修改。
- 本轮额外仅追加 Q-014 的 T-12 已合入事实、唯一非 T PROGRESS 行及本报告；
  T-12 原审重放 tip 不变，最终 main a615adbc，证据为 PROGRESS:31、t12 报告与
  `t12-independent-rereview.md`。原作者最终两处专属 52/原反例 4/9 局 585 步及四项均 0、
  默认 2173/62；d089f55 慢测全依赖树等价保留，本文档 worker 没有重跑该 slow。
- T-19 → T-20 仍排队未合，T-25 标准出口尚未写；内部时序确认与 cost_complete 强约束不变。
  本次不运行 perf 60 或 slow 2，不接业务、不 push/PR，不复活旧 parallel-workflow 分支。
  本轮最终精确 tip、分支/main 实测结果、唯一进度行及租约释放在发生后随 worker_done 给出。

### 已发生的精确合入与两处复验

记录提交 `508067970a2e70a60a8b28936023a55c8cbe3f37` 在分支实跑四项/diff 全部 exit 0：
format 146 文件、ruff 通过、mypy 47 源文件、pytest 2173 passed / 62 deselected / 27.77s。
确认 main 检出正确、干净且 a615adbc 是该已测 tip 的祖先后，实际执行精确
`git merge --ff-only 508067970a2e70a60a8b28936023a55c8cbe3f37`，exit 0、Fast-forward。
main 在同一精确 tip 再实跑四项/diff 均 exit 0：format 146、ruff 通过、mypy 47、
pytest 2173 passed / 62 deselected / 27.88s。两处示例/保护范围脚本均 exit 0，05 blob 不变；
两工作区均干净。默认排除 perf 60 + slow 2，0 skipped，本轮没有运行这些排除项。
唯一非 T 进度为 `docs/PROGRESS.md:32`，原 T-12 第 31 行未改。
本次事实补记仅更新本报告与同一进度行；最终记录 tip、其分支/main 复验及租约释放
随 worker_done 记录，不在文档中自引用或预写尚未发生的检查结果。
