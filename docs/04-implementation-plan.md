# 04 实施计划（v0.1）

> 用途：交给 Codex / DeepSeek 等编码 agent **每 agent 逐卡**实现。每个任务独立可验收，按真实依赖并行派工、排队合入。
> 统筹规则见第 1 节；字段级契约见 `05-interfaces.md`；架构见 `03-architecture.md`。

---

## 1. 协作规则（给编码 agent）

1. **每 agent 一次只做一张任务卡**（`T-xx`），不是全仓一次一张卡。主人 2026-11-28 已授权多 agent 在独立工作区各负责模块并行，最多约 5 条活跃开发线；旧全局串行措辞不再阻止已授权并行。开始前阅读该卡需求和契约，前置条件见 §4。
2. **不得自行修改** `docs/` 下的需求和冻结契约。发现矛盾或缺失公开签名/字段时，先向协调者提交问题材料，由协调者统一分配 `QUESTIONS.md` 编号并登记，等待架构师裁决；只暂停受影响的卡，其他独立线继续。
3. 每个任务必须带测试；完成标准是任务专属验收通过，并逐项执行四项检查（任何一项失败不得合入）：
   ```bash
   uv run ruff format --check
   uv run ruff check
   uv run mypy src
   uv run pytest
   ```
4. 依赖方向不得反转：`core` 不能 import 其他包；`engine` 不能 import `agents/show/server`（用 `tests/test_layering.py` 强制）。
5. 不引入需求外的第三方依赖；确需引入时按第 2 条集中登记、裁决。
6. Worker 将交付证据写入专属仓外报告：任务、基线/交付 SHA、改动文件、专属及四项检查退出码、实际测试数、跳过项和遗留问题；精确交付 SHA 可随交付消息记录，避免报告自引用。旧报告为历史验收记录，见 Git 历史；现行约束见 [裁决参考](reference/decisions.md)。**Worker 不并发写 `PROGRESS.md` 或 `QUESTIONS.md`**；进度由协调者每合一支验证后追加。
7. 不读取/打印真实 API 密钥，不购买服务、不自行改模型或配置；涉及真实调用的测试用 `@pytest.mark.live` 标记，默认跳过，真实接入仍须满足各卡的资源及授权门槛。
8. **每张卡独立工作区和分支**：从已核实的最新本地 `main` 建 `<执行者>/tXX-<主题>`，记录基线 SHA、干净状态及模块/文件所有权，不直接在 `main` 开发。协调者派卡时列明实现、镜像测试和报告文件，每个文件同一时刻只有一个写者；公共 `__init__.py` 导出、`cli.py`、配置/锁文件、共享测试由协调者统一安排单一写者，必要时明确委派该卡 worker，不因模块并行而各自抢改。
9. 提交前自审允许改动范围、冻结契约、分层和测试证据，正常 commit；提交信息采用 `feat(core): T-03 implement move comparison` 等“类型(模块): 任务号 + 行为”，文档维护用 `docs(plan): ...`。交付只覆盖本卡，不能借并行跳过逐卡验收或捎带下一张卡。
10. **Worker 交付前对齐 main**：在自己的分支执行 `git rebase main` 到届时最新 `main`，解决自己分支的冲突，重跑该卡专属验收与四项检查，记录新基线及精确交付 SHA，再交付待统一审查；不得自行合 `main`。只允许改写自己的未推送任务分支历史，不改别人分支/提交，不 force-push。实际合入前若 `main` 又更新，须再次 rebase、解决冲突并重验；旧 SHA 的通过证据不能替代新 SHA。
11. **协调者统一审查、排队合入**：安排架构审查，复核所有权、契约、验收证据及精确 SHA；按队列逐支合入。按主人已有本地合入授权，确认目标检出 `main`、干净且其 tip 为该已测 SHA 的祖先后，执行 `git merge --ff-only <已测试精确SHA>`；每合一支在 `main` 重跑该卡专属验收与四项检查，通过后追加 PROGRESS，再处理下一支。不能快进、检查失败或基线变化时先解决并重验，不覆盖、不并发合入。
12. **本地合入与远端发布分开**：有远端且已授权远端协作时，按仓库约定推任务分支并提交 PR，经统一审查和检查后合入；没有远端的本地任务不要求开户、配置远端或创建 PR。推送须已有明确目标仓库、目标分支和发布授权，不从任务实现授权推断；已推送分支需要改写时先交协调者处理，不自动强推。

### 1.1 派工来源与执行者

下表仅是**历史推荐派工的规划来源**，不是完成记录或本轮执行者限制；当前并行授权见 §1。来源为架构师
2026-11-27 既有草稿 `~/.orca/bots/cluade/memory/pkddz-dispatch.md`；
2026-11-27 协调者补充确认 T-03 拟派 DeepSeek；实际派工以协调者最新分配为准。
草稿仍称 T-00/T-01 已完成、189 测试，已落后于仓库；真实进度只看 PROGRESS、代码和提交。

| 任务 | 推荐执行者 | 来源 / 派前缺口 |
|---|---|---|
| T-00、T-01 | 历史已完成，执行者见提交记录 | 草稿未重新分配 |
| T-02、T-04、T-06、T-07、T-09、T-10 | Codex | 既有草稿 |
| T-03、T-05、T-08、T-11～T-14、T-16 | DeepSeek（Orca agent `dsh`） | 既有草稿；T-03 另有协调者确认 |
| T-15、T-17、T-20～T-22、T-24、T-25 | Codex | 既有草稿 |
| T-18、T-19、T-26、T-27 | DeepSeek（`dsh`） | 既有草稿 |
| T-23 | 人工负责真实资源与执行授权，编码 agent 配合验收 | 既有草稿 |
| T-28～T-33 | Codex | 既有草稿 |
| T-34～T-37 | 待协调者 / 架构师分配 | 草稿仅写“待细化”；下文补验收卡，不冒称已有分配 |

已有 CLI 安装记录只证明可发现本地 agent；`dsh` **仍需首次配置**，未验证真实模型 API 访问，
本轮可由 Codex 执行，不等待或代做 dsh 配置，不购买服务、不改模型、不打印秘密。
执行者每次负责一张卡，架构师负责审查和里程碑检查；CLI 安装/模拟通过都不是实际接入验证。

### 1.2 验收命令的执行约定

- 以下专属命令均在仓库根目录、**对应任务实现后执行**。截至 §6 的本轮基线，T-00～T-03 已有测试，其余测试路径是待交付路径：Python 镜像实现模块（06 §7），跨模块行为单独命名；不能把文件不存在、未收集到测试或跳过当作验收通过。
- 每张卡还须执行 §1 四项。当前 `pyproject.toml` 默认排除 `live/slow/perf`，不排除 `oracle`；显式验收这些标记时用 `-o addopts='' -m <标记>`，分别记录结果。可选 oracle 环境未具备时如实记“未验证”，不能宣称 AC-03 通过。
- 前端命令由 T-28 建立 `web/package.json` 的 `typecheck`（tsc）、`test`（vitest）、`build`（Vite）脚本；测试路径位于 `web/src/` 对应模块。这些命令及前端目录目前尚不存在。浏览器/媒体人工验收要记录环境、输入样本和产物路径，模拟通过不替代真实资源验收。
- 当前配置以 `uv sync` 安装 dev、`uv sync --extra server --extra llm` 安装已声明 extras；尚无 `oracle` extra，T-06 应落实其既定可选安装或 vendor 方案，不能现在运行不存在的 `--extra oracle`。

---

## 2. 里程碑总览

| 里程碑 | 任务 | 完成标志 |
|---|---|---|
| M0 骨架 | T-00 | 工程可安装、CI 命令可跑 |
| M1 规则 | T-01 ~ T-06 | AC-01、AC-03 通过 |
| M2 比赛 | T-07 ~ T-12 | AC-02、AC-05、AC-06、AC-07 通过 |
| M3 赛事 | T-13 ~ T-16 | AC-08 通过；`pkddz run` 用 bot 跑完 2 牌组 |
| M4 模型 | T-17 ~ T-23 | AC-04、AC-09 通过 |
| M5 演出 | T-24 ~ T-33 | AC-10、AC-11、AC-12 通过 |
| M6 扩展 | T-34 ~ T-37 | Claude Code 赛道、叫分表演赛、离线渲染 |

---

## 3. 任务清单

### M0 骨架

**T-00 工程初始化**
- 产出：`pyproject.toml`（uv、Python ≥3.12、依赖组 `dev`/`llm`/`oracle`）、`src/pkddz/` 空包结构（按 03 §3）、`tests/test_layering.py`、`ruff`/`mypy`/`pytest` 配置、`.gitignore`（含 `data/`、`.env`）、`docs/PROGRESS.md`、`docs/QUESTIONS.md`、`README.md`。
- 专属验收：`uv sync`、`uv run pkddz --help`、`uv run pytest tests/test_layering.py tests/test_code_rules.py`；安装成功、命令入口可用、骨架分包与强制规范检查通过，另执行 §1 四项。依赖安装以 §1.2 的真实配置为准。

### M1 规则引擎（core）

**T-01 牌面与编码** — FR-RULE-06
- `cards.py`：点数索引、具体牌 ID(0–53)↔点数、`CountVec`、`parse(text)`（容错规则见 03 §4）、`to_text(vec)`。
- 测试：往返转换、各种容错写法、非法输入抛 `ParseError`。
- 专属验收：`uv run pytest tests/core/test_cards.py`；覆盖 54 张 ID、15 维物理张数、规范文本往返、PASS 独占及非法输入；解析按 05 §1 v0.2 / Q-002、Q-003 B，完整别名接受、拆开的别名拒绝。

**T-02 牌型识别** — FR-RULE-01、FR-RULE-03
- `rules_config.py`（默认值见 FR-RULE-03）、`patterns.py: classify(vec, cfg) -> Move | None`。
- 测试：每种牌型的正例与反例；边界：顺子含 2、`KA2` 连、默认双王不能当对子带、飞机翅膀含炸弹、翅膀与主牌冲突等。表驱动测试 ≥ 80 例；多解优先级、重复单翅膀及对子拆分按 Q-004、Q-005 A。
- 专属验收：`uv run pytest tests/core/test_patterns.py tests/core/test_patterns_boundaries.py tests/core/test_patterns_kickers.py tests/core/test_rules_config.py`；全部牌型、规则开关默认/开启分支及已裁决边界通过，不能用旧草稿替代裁决。

**T-03 压制关系** — FR-RULE-02
- `compare.py: can_beat(move, prev) -> bool`。
- 测试：同型同长、长度不同不可压、炸弹/王炸、小炸被大炸压。
- 派卡（历史，T-03 已完成）：前置 T-02；原推荐 DeepSeek（`dsh`），实际执行见提交。必读 02 FR-RULE-02、03 §4、05 §2、06 全文及 Q-004/Q-005；仅交付 `core/compare.py`、协调者分配的必要 `core/__init__.py` 公开导出、`tests/core/test_compare.py` 和专属报告，不实现动作生成、不改牌型识别或 05；PROGRESS 按 §1 统一追加。
- 专属验收：`uv run pytest tests/core/test_compare.py`；表驱动覆盖每种普通牌型及炸弹同型同长的大/小/相等主点数（相等及自比为假）、连续型长度不同、普通异型不可压、带牌大小不参与比较；炸弹压普通牌、普通牌不能压炸弹、大小炸弹、王炸压普通牌/炸弹、普通牌/炸弹不能压王炸、王炸自比为假。用已合法识别的 Move 构造比较样例。
- 边界：06 §6.3 已给 `can_beat` 参数前提为两者均非 PASS；不凭空增加 `None`、PASS 的压制规则或新公开签名，后续首出与 PASS 合法性由 T-04/T-10 验证。交付时记录本命令与 §1 四项的退出码和测试数；已完成状态见 §6，无真实 API 依赖。

**T-04 合法动作生成** — FR-RULE-04、FR-RULE-05
- `movegen.py: legal_moves(hand, prev, cfg) -> list[Move]`，去重 + 固定排序。
- 测试：手工构造局面的期望集合；hypothesis 性质测试：每个结果都能被 `classify` 识别且是手牌子集；非 PASS 跟牌用 `can_beat(move, prev)` 验证，首出和 PASS 按对应合法性条件单测。
- 性能：`tests/core/test_perf.py` 最坏局面 ≤ 50ms（标记 `perf`）。
- 专属验收：`uv run pytest tests/core/test_movegen.py`；自由出/跟牌的精确集合、允许时 PASS 在首位、其余按 05 §2 牌型顺序及主点/带牌点升序、无重复，性质测试覆盖合法且属于手牌。另跑 `uv run pytest -o addopts='' -m perf tests/core/test_perf.py`，记录最坏 20 张局面、计时方式和本机耗时，≤50ms；不把默认跳过性能测试当通过。

**T-05 计分** — FR-RULE-09、FR-RULE-10、FR-STAT-01
- `scoring.py`：正式分（±2/±1）、表演赛倍数（炸弹、王炸、春天、反春）。
- 测试：正式赛地主胜 `[2,-1,-1]`、任一农民胜 `[-2,1,1]`，阵营与符号正确、总和为零；炸弹/王炸/春天/反春均不能改变正式积分。表演赛分别验证无翻倍、每种因素单独 ×2、多个炸弹与一个王炸累计、与春天或反春组合；底分取叫分 1/2/3 的样例，断言每次翻倍与最终分值，不能混入正式榜单。
- 专属验收：`uv run pytest tests/core/test_scoring.py`；用表驱动的明确输入/期望分覆盖上述场景。此处只做纯计分，叫分过程留给 T-36；内部接口见 Q-006，仍有契约缺口时先报协调者集中登记 QUESTIONS，不自行选择地方规则。全部离线，不需模型或服务账号。

**T-06 DouZero 差分测试** — FR-RULE-11、AC-03
- `tests/oracle/`：可选依赖；随机 10,000 个局面对比合法动作集合；差异分类输出到报告，未解释的差异让测试失败。
- 若 DouZero 安装困难，可只引入其 move generator 源文件到 `tests/oracle/vendor/`，保留 Apache-2.0 许可证头。
- 专属验收：`uv run pytest -o addopts='' -m oracle tests/oracle`；固定可复现种子生成 10,000 局面，对比去重后的点数动作集合；报告种子、样本数、配置差异和最小反例，未解释差异失败。可选环境缺失必须单列未完成 AC-03，不能空跑通过；不需要付费 API。

### M2 比赛引擎（engine + store）

**T-07 事件与状态折叠** — FR-ENG-01、FR-ENG-02、NFR-02
- `events.py`（05 §2 全部事件）、`state.py: fold(events) -> GameState`，每次折叠后做 54 张牌守恒检查。
- 专属验收：`uv run pytest tests/engine/test_events.py tests/engine/test_state.py`；冻结事件字段、合法状态转换、发牌 20/17/17（底牌已含于地主，不重复计数）、连续两家 PASS 后恢复首出、胜负结束、逐步守恒与重复/丢牌拒绝；相同事件折叠结果一致。

**T-08 存储层** — 03 §8
- `store/db.py`（建表、WAL、迁移版本号）、`store/repo.py`（追加事件、读事件、幂等表、调用日志）、`redact()`。
- 测试：事务原子性（事件与幂等记录同成同败）；redact 覆盖已知密钥格式。
- 专属验收：`uv run pytest tests/store`；临时 SQLite 验证 WAL/版本、追加与重读顺序、事务中途故障回滚事件及幂等记录、重开数据库读取一致；调用日志和 JSONL 元数据/事件/调用记录符合 05 §7，使用合成占位凭证测试脱敏，不读取真实密钥。

**T-09 观测与信息隔离** — FR-AGT-05、NFR-03
- `observation.py: build_observation(state, seat)`、`build_referee_view(state)`。
- 测试：序列化后的玩家观测中不出现他家任何牌 ID 和种子（AC-04 的引擎层部分）。
- 专属验收：`uv run pytest tests/engine/test_observation.py`；对三个座位分别验证自己手牌/公开底牌/历史/预算正确、他家未公开手牌与种子/裁判数据不泄露，公开已出牌不误判为泄露；台词/表情/理由不进入观测，裁判视图另测全知数据。

**T-10 GameEngine 提交与判罚** — FR-ENG-03、FR-ENG-05、FR-ENG-08
- `game.py`：`start()`、`submit(seat, turn_id, request_id, text)`、`tool_called()`；锁、幂等、过期、纠正一次、判负。
- 测试：AC-05、AC-06（非法 → 纠正 → 再非法 → 判负；首出不能 PASS）。
- 专属验收：`uv run pytest tests/engine/test_game.py`；成功提交/出完结束、五类规则错误码、一次纠正成功与再次非法判负、旧 turn/非本人回合/结束后拒绝、重复 request 返回首次结果且不重复落事件；并发重复提交只生效一次，首出 PASS 返回 MUST_PLAY。

**T-11 预算与时钟** — FR-ENG-04、FR-ENG-06
- `budget.py`：比赛时钟（可暂停）、查询/提交分开计数、超时判负；`suspend()/resume()`。用可注入的假时钟做测试。
- 专属验收：`uv run pytest tests/engine/test_budget.py`；按 FR-ENG-04 与 05 §3 验证 120 秒/16 查询/2 提交边界、失败调用计数及观测剩余预算；假时钟验证截止、暂停/恢复、平台故障不扣时/预算、重试耗尽进入 SUSPENDED 而非选手判负，不用真实 sleep。

**T-12 测试 bot 与随机对局** — AC-02、AC-07
- `agents/bots/`：`random_bot`（随机合法动作）、`greedy_bot`（最小可压）、`faulty_bot`（按配置出非法牌/超时）。
- 测试：10,000 局随机对局无异常且守恒（标记 `slow`）；中途“崩溃”（丢弃内存状态）后从 DB 恢复，最终结果与不中断时一致。
- 专属验收：`uv run pytest tests/agents/bots tests/engine/test_recovery.py`；固定随机源验证三类 bot 行为及恢复后的状态、事件和结果一致。另跑 `uv run pytest -o addopts='' -m slow tests/engine/test_random_games.py`，实际完成 10,000 局、每步守恒，无模型调用。

### M3 赛事与统计

**T-13 牌组集** — FR-TOUR-01
- `dealset.py`：主种子 → N 个牌组 JSON；规范化序列化后 SHA-256 作为 ID；`pkddz dealset create --seed --count`。
- 专属验收：`uv run pytest tests/tournament/test_dealset.py`；同种子/数量逐字节相同、哈希可复算、不同种子改变牌组、每副 54 张唯一且底牌正确，CLI 用临时输出目录验证 `dealset create --seed <测试种子> --count 2`，不改正式赛牌组数决定。

**T-14 轮座** — FR-TOUR-02
- `rotation.py`：6 种排列；测试每名选手地主 2 次、各农民位 2 次。
- 专属验收：`uv run pytest tests/tournament/test_rotation.py`；三名选手 6 个唯一排列无遗漏、每个座位各 2 次、顺序确定且不改变原牌组；2 牌组对应 12 局。

**T-15 调度器** — FR-TOUR-03 ~ 06
- `config.py`（赛道 YAML，见 05 §6）、`runner.py`（asyncio 并发、按供应商限流、费用上限、断点续跑）；`pkddz run configs/tracks/bot_demo.yaml`。
- 专属验收：`uv run pytest tests/tournament/test_config.py tests/tournament/test_runner.py`，再运行 `uv run pkddz run configs/tracks/bot_demo.yaml`；bot 配置跑完 2 牌组 12 局。模拟供应商/费用验证局间并发上限、局内串行、达到费用上限不开新局/已开局继续、重启跳过已完成局；不为测试启用付费调用。

**T-16 统计** — FR-STAT-01 ~ 05、AC-08
- `scoreboard.py`、`bootstrap.py`（以牌组为单位重采样，固定随机种子）；`pkddz stats <track>` 输出 Markdown/CSV/JSON。
- 专属验收：`uv run pytest tests/stats`；2 牌组 ×6 局的手算积分与各指标一致、不完整轮座排除、跨赛道仅取双方完成牌组；bootstrap 固定种子 ≥5,000 次、按牌组重采样且 95% 区间可复现，CLI 三种输出数值一致。

### M4 模型接入

**T-17 统一工具层** — FR-AGT-01、FR-AGT-03
- `agents/tools.py`：5 个工具的 pydantic 参数/返回模型（05 §3）、`dispatch()`、预算计数；`PlayerSession`。
- 专属验收：`uv run pytest tests/agents/test_tools.py`；5 个工具的参数/响应符合 05 §3、参数无座位、会话绑定座位、分页/过滤/200 上限与固定排序、记牌器仅用可见信息、调用计数及提交错误透传；首条完整观测即可直接提交，不提供出牌建议。

**T-18 Schema 导出** — FR-AGT-02
- `schema_export.py`：→ OpenAI / Anthropic / Gemini / MCP；快照测试（`tests/agents/snapshots/`）。
- 专属验收：`uv run pytest tests/agents/test_schema_export.py`；同一工具源导出四种格式并与已审快照比较，5 个工具及必填字段/枚举/限制一致、无座位参数；不靠自动更新快照掩盖契约变化，不需 SDK 网络请求。

**T-19 比赛说明与提示词 v1** — FR-AGT-03
- `agents/prompts/v1/`：`system.md`（规则摘要、编码、工具说明、排序不代表优劣、预算说明）、`turn.md`（观测模板）。中文。版本号写入事件。
- 专属验收：`uv run pytest tests/agents/test_prompts.py`；渲染中文模板后包含完整观测、预算、工具和“排序不代表优劣”，不夹带对手隐私或演出台词；固定样例验证版本号进入事件，局间不共享历史。

**T-20 LLM 适配器基类与错误分类** — FR-AGT-04、FR-AGT-07、FR-ENG-06
- `agents/base.py`：驱动循环、文本无工具时提醒一次、`RetryableProviderError` / `AgentFault`、调用日志、费用核算（`configs/pricing.yaml`）。
- 测试：用假供应商（脚本化响应）覆盖：正常、非法后纠正、只说话不调工具、429 重试暂停时钟。
- 专属验收：`uv run pytest tests/agents/test_base.py`；脚本响应覆盖上述分支及网络/5xx/overloaded、重试上限挂起、选手故障判罚；局内保留本座位历史/局间隔离、模型配置与输入输出/usage/耗时/费用日志完整且脱敏，价格用合成配置，不访问真实服务。

**T-21 三家适配器** — FR-AGT-02、FR-AGT-08
- `openai_agent.py`、`anthropic_agent.py`、`gemini_agent.py`：各用官方 SDK 原生工具调用；启动前配置校验。
- 测试：录制/伪造响应的单测；`@live` 冒烟测试各跑 1 局。
- 专属验收（离线）：`uv run pytest tests/agents/test_openai_agent.py tests/agents/test_anthropic_agent.py tests/agents/test_gemini_agent.py`；伪造官方响应覆盖工具调用/usage/错误映射，缺模型 ID、推理配置、环境凭证或费用上限时拒绝真实启动。真实验收：资源及费用授权齐备后才运行 `uv run pytest -o addopts='' -m live tests/agents/test_live_adapters.py`，三家各 1 局；单列真实未验证项。

**T-22 MCP Streamable HTTP** — FR-AGT-09、AC-04
- `mcp_server.py` + `server/player_api.py`：[REDACTED_TOKEN] 对应 (game, seat)；与进程内调用共用 `PlayerSession`。
- 测试：用座位 A 的 token 调用全部工具，断言无他家信息；伪造/过期 token 被拒。
- 专属验收：`uv run pytest tests/agents/test_mcp_server.py tests/server/test_player_api.py`；本地测试客户端调用 `/mcp` 及全部玩家路由，验证 5 工具 Schema/结果与进程内会话一致、伪造/过期/局结束凭证拒绝、不能跨局跨座位或访问裁判数据；只存 token 哈希，用合成测试凭证，无外部 API。

**T-23 真实小赛** — AC-09
- `configs/tracks/api_pilot.yaml`：三家各 2 牌组 12 局；产出成本测算报告 `历史验收记录（见 Git 历史）`（单局平均 token、费用、耗时、非法率）。**需你提供密钥与费用上限后执行。**
- 专属验收：先用 `uv run pytest tests/tournament/test_api_pilot.py` 离线验证预检拒绝缺项、模拟 2 牌组 12 局完整轮座和成本报告汇总。真实模型 ID/推理参数/已由主人安全配置的环境凭证/明确费用上限与运行授权齐备后，才运行 `uv run pkddz run configs/tracks/api_pilot.yaml`；核对三家参与的 2 个完整六局轮座、日志与成本报告，实际不足 12 局不得称 AC-09 通过。无需读取/打印密钥，也不能采用 05 示例费用作为授权。

### M5 演出

**T-24 裁判 API 与 WS** — FR-DIR-01、FR-DIR-05
- `server/referee_api.py`（全知视角、赛事列表、事件流）、`server/ws.py`（导演台→舞台广播），裁判 token 独立。
- 专属验收：`uv run pytest tests/server/test_referee_api.py tests/server/test_ws.py`；本地客户端验证独立裁判鉴权、赛事/全知视图/事件 from_seq、暂停恢复及 05 §4.3 三类同步消息，玩家凭证不能访问裁判路由，导演与舞台收到相同状态。

**T-25 时间轴编译** — 03 §7.1
- `show/timeline.py`：事件 → 片段；思考时长压缩；`show/overrides.py`。测试：AC-11（覆盖后事件哈希不变）、同输入同输出。
- 专属验收：`uv run pytest tests/show/test_timeline.py tests/show/test_overrides.py`；固定事件的各轨道/起止时刻与 05 §5 一致、思考压缩边界可复现、六种覆盖操作结果正确，修改覆盖前后事件字节哈希完全相同。

**T-26 TTS 接口** — FR-TTS-01 ~ 03、FR-TTS-05
- `tts/base.py`、`macos_say.py`（`say -o` → wav）、`wav_import.py`；输出时长 + 20ms 音量包络；按文本哈希缓存。
- 专属验收：`uv run pytest tests/tts`；合成 WAV/替身进程验证接口、角色音色配置、时长、20ms 包络、文本哈希缓存命中、无台词系统报牌及失败反馈。另在 macOS 用 `macos_say` 生成一条测试报牌并播放/核对 WAV 时长；真实本地 say 与模拟结果分别记录，不引入云 TTS。

**T-27 导出** — FR-TTS-04
- `show/export.py`：SRT、分角色音轨（按时间轴拼接）、时间轴 JSON。
- 专属验收：`uv run pytest tests/show/test_export.py`；固定时间轴断言 SRT 序号/毫秒时间/文本、三角色音轨的静音间隙与片段偏移、时长和 JSON 内容可回读；使用本地短 WAV，不需付费音源。

**T-28 前端骨架与类型生成**
- `web/`：Vite + React + TS；从后端 JSON Schema 生成 `shared/types.ts`；路由 `/director`、`/stage`。
- 专属验收：建立 §1.2 脚本后运行 `npm --prefix web run typecheck`、`npm --prefix web run build`、`npm --prefix web run test -- --run src/shared src/routes`；验证 Schema 生成类型一致、重复生成无差异、两路由可加载。前端后续各任务均追加 typecheck/build；不把 Python 四项当作前端测试。

**T-29 时间轴求值** — FR-STG-07、AC-10
- `web/src/timeline/evaluate.ts`：纯函数；vitest 测试：任意 t 的状态与“从 0 播放到 t”一致。
- 专属验收：`npm --prefix web run test -- --run src/timeline`；固定种子任意前后跳转 50 次，逐项核对手牌/轮次/比分/动作归一化进度/镜头/音频偏移，与顺序播放及事件重建一致；覆盖片段边界、暂停与倍速，不依赖真实时钟。

**T-30 导演台（2D）** — FR-DIR-01 ~ 04
- 三家手牌、历史、跳转、暂停、倍速、切镜头、标记精彩、编辑台词/留白并保存覆盖文件。
- 专属验收：`npm --prefix web run test -- --run src/director`；离线事件与模拟 API 验证各控件、0.5×～8×、跳转/镜头同步、编辑保存/重新载入和事件哈希不变；再用本机 bot 回放操作一遍并记录结果，不能只验静态截图。

**T-31 舞台 2D 叠层** — FR-STG-06
- 先做纯 2D 版舞台（手牌、比分、字幕、计时器、动作提示），1920×1080 固定画布。可以先用它录第一版样片。
- 专属验收：`npm --prefix web run test -- --run src/stage/overlay`；固定状态核对全部叠层、地主标识、字幕起止与计时器，模拟 WS 的暂停/跳转/倍速与 >100ms 偏差校正；浏览器按 1920×1080 查看 `/stage` 无控制按钮且与导演同步。

**T-32 3D 场景与角色** — FR-STG-01 ~ 05
- R3F 演播厅、牌桌、三个 VRM、7 种动作（`mixer.setTime` 驱动）、口型、镜头预设与过渡、特效。素材写入 `assets/CREDITS.md`。
- 专属验收：`npm --prefix web run test -- --run src/stage/scene`；替身 VRM/mixer 验证 7 动作、5 镜头及过渡、6 特效、20ms 包络口型和任意 seek 的确定性。真实角色待主人确认来源后，在 M 系列 Mac 用实际素材核对三角色显示/动作/口型及 1080p 30fps，CREDITS 完整；离线占位测试可先做，不替主人选角色，也不将其资源待决写成 T-03 阻塞。

**T-33 录制样片** — AC-12
- OBS 场景说明 `docs/obs-setup.md`；录一局包含切镜头、暂停解说、结算画面的样片。
- 专属验收：`uv run pytest tests/show/test_recording_artifacts.py`（待交付：用样例媒体元数据验证录制规格检查）；实际录制输出约定为 `data/exports/sample.mp4`，运行 `ffprobe -v error -show_entries stream=codec_type,width,height,r_frame_rate -show_entries format=duration -of json data/exports/sample.mp4`，核对 1920×1080/30fps、音轨与整局时长；人工通看切镜头/解说/结算、无控制按钮/明显掉帧，证据写专属报告，由协调者记入 PROGRESS。离线元数据测试不能代替 OBS 实录。

### M6 扩展

**T-34 MCP stdio 转接** — FR-AGT-10
- 产出：在既定 MCP 模块中实现 stdio → T-22 HTTP 服务转发，共用相同 5 工具和座位凭证，不在转接器实现游戏规则。
- 专属验收：`uv run pytest tests/agents/test_mcp_stdio.py`；离线回环 HTTP/模拟上游验证工具列举、参数/结果/错误透传、凭证绑定与无额外权限；子进程验证 stdio 协议输出不混入日志、断开/退出可收尾。再用本地 HTTP 服务与 MCP 客户端完成一次列工具和提交；不需模型账号，不把回环通过当作 T-35 真实 Claude Code 已验证。

**T-35 Claude Code 赛道** — FR-CC-01 ~ 04（隔离配置、工具白名单自检、独立 key）
- 产出：独立工作目录/配置、启动前实际工具集校验、与 Claude API 选手同底层模型版本且独立凭证、复用同牌组集、成绩分开展示；不增加任何内置读写/执行工具权限。
- 专属验收（离线）：`uv run pytest tests/agents/test_claude_code_track.py`；用假 CLI/工具列举响应验证记忆/插件/内置工具禁用，额外工具、缺必需工具、模型版本不匹配或未配置独立凭证时拒绝启动；两局目录/历史隔离、同牌组哈希与独立榜单正确，不读取真实 key 内容。
- 真实边界：主人完成独立凭证的安全配置、确认底层模型版本/费用授权，且本地 Claude Code/stdio 服务可用后，才运行 `uv run pytest -o addopts='' -m live tests/agents/test_live_claude_code_track.py`；记录实际工具白名单和可复核对局，逐项核对 FR-CC-01～04。CLI 安装或模拟通过均不能替代真实验证，不自动建账号或启用付费服务。

**T-36 叫分表演赛** — FR-BID-01、FR-BID-02
- 产出：既定引擎/赛事流程中的一轮递增叫分和独立倍数榜单，复用 T-05；不扩展癞子、加倍或明牌玩法。
- 专属验收：`uv run pytest tests/engine/test_bidding.py tests/tournament/test_exhibition.py`；脚本 bot 覆盖合法不叫、1/2/3 递增叫分、未高于当前叫分的数值叫分拒绝、叫 3 即停、三家不叫记录后重新发牌；指定叫分序列的地主/底分、炸弹/王炸/春天/反春计分与 T-05 一致，表演赛不进入正式榜单，同输入事件重放一致。
- 边界：上述均用离线 bot，不依赖付费 API；新增叫分事件若不能由现有契约表达，派工时先由协调者集中登记 QUESTIONS 取得契约裁决，不能自行修改冻结 05，也不能把标题视为新增事件字段的授权。

**T-37 离线逐帧渲染** — FR-STG-08（Playwright + ffmpeg）
- 产出：03 §7.2 的 `?render=1` 关闭本地时钟、`window.__seek(t)` 和本机 Playwright 截图/ffmpeg 合成流程；只渲染既定时间轴，不新增自动剪辑。
- 专属验收：`npm --prefix web run test -- --run src/timeline src/stage/render`，以及 `uv run pytest tests/show/test_offline_render.py`；虚拟 seek/替身截图与合成进程验证 30fps 的帧号→时间映射、首尾帧/片段边界、渲染时不自行走钟、任意顺序 seek 得到相同状态、失败不冒称已输出视频。
- 真实边界：本机具备 Playwright 浏览器、ffmpeg 及可用舞台素材后，执行 `uv run pytest -o addopts='' -m slow tests/show/test_offline_render_integration.py`（待交付的真实本地渲染测试），渲染固定短时间轴并用 ffprobe 验证 1080p/30fps、帧数/时长与时间轴对应；抽查字幕/镜头/动作/音频偏移同步。模拟通过不能替代真实浏览器/ffmpeg 结果，无云渲染或付费资源需求。

---

## 4. 关键路径与并行

### 4.1 独立模块与所有权

旧链式图混合了开发前置和端到端验收顺序，不再作为全仓串行锁。独立线可以先实现并用固定样例/替身验证，
前提是消费的**公开签名与字段已冻结**，且文件所有权不重叠；05 或卡片未定义的部分不能自行补契约，
须先按 §1 集中到 QUESTIONS 裁决。已有内部约定见 Q-006～Q-008，05 保持冻结。
下表实现路径相对 `src/pkddz/`，测试及报告路径相对仓库根目录。

| 独立卡 | 专属实现 / 镜像测试（另含 `历史验收记录（见 Git 历史）`） | 真实前提与并行边界 |
|---|---|---|
| T-04 | `core/movegen.py`、`tests/core/test_movegen.py`、`tests/core/test_perf.py` | 依赖已完成 T-01/T-02/T-03 的牌、Move、规则配置与压制接口；无需等 T-05 |
| T-05 | `core/scoring.py`、`tests/core/test_scoring.py` | 纯计分依赖已定规则及 Q-006 内部接口；无需 T-04，不判断春天触发过程 |
| T-07 | `engine/events.py`、`engine/state.py`、`tests/engine/test_events.py`、`tests/engine/test_state.py` | 依赖 05 §2 事件字段、已有 core 类型与 Q-007 折叠/序列化约定；无需 T-04/T-05/T-08，不实现存储或计分 |
| T-13 | `tournament/dealset.py`、`tests/tournament/test_dealset.py` | 依赖牌 ID 及 Q-008 的生成/规范化格式；无需 T-12；本轮协调者另授予 `cli.py` 的 dealset 子命令挂载和必要 tournament 导出，其他线不改 CLI |
| T-26 | `tts/base.py`、`tts/macos_say.py`、`tts/wav_import.py`、`tests/tts/` | TTS 公开签名、音频/包络/缓存字段须先冻结，缺失先集中裁决；本地音频模块无需等 T-12/T-25，真实 say 验收仍单列 |

本轮 T-04 开发中，T-05/T-07/T-13 为已授权的其他独立线；表中 T-26 说明可独立准备的边界，
不表示已派工或已完成。协调者按约 5 条活跃开发线的上限分配；公共 core 导出仍由协调者在队列集成。
**T-13 和 T-14 是两张卡**：同一 agent 须先交付 T-13 并经逐卡验收、审查，再接受 T-14；
若分给不同 agent，仍需独立分支、所有权、报告和验收，不以“赛事模块并行”合并两张卡。

### 4.2 集成与里程碑门槛

- T-06 的真实 10,000 局差分仍依赖 T-04 的动作生成及可用 oracle 环境。
- T-08 可依冻结事件/存储格式开发，T-09 消费 T-07 的状态接口；缺失接口仍先裁决。**T-10 集成**须具备 T-04 合法动作、T-05 计分、T-07 事件/状态和 T-08 幂等事务；T-11 预算按冻结接口准备，T-12 随机对局/恢复还须完成 T-10/T-11 及所用观测能力，不能用替身宣称集成通过。
- T-13/T-14 的牌组与轮座可独立准备；T-15 实际调度须接通 T-12 bot 对局、T-13 牌组、T-14 轮座，T-16 的完整统计仍需实际完整六局轮座数据。
- T-17～T-22 可按已冻结的工具/适配接口分模块准备，真实联通仍须满足引擎、预算、观测和鉴权依赖；T-23 的真实小赛及费用授权门槛不变。
- T-24/T-25 可先按冻结事件、视图及时间轴格式开发，真实演出联通仍需 T-12 对局数据及对应 API；T-27 需 T-25 时间轴和 T-26 音频产物。T-28～T-33 的前端/舞台仍须满足各卡输入与真实资源验收，M5 与 M4 可并行；提前开发不等于里程碑已通过。

---

## 5. 架构师检查点

协调者在各卡排队合入前安排架构审查，并在每个里程碑结束复核：冻结契约、分层测试、覆盖率（core ≥ 95%，engine ≥ 90%）、集中维护的 `PROGRESS.md` 与 `QUESTIONS.md`。评审通过才宣称该里程碑完成或进行依赖它的集成验收；独立模块可按 §4 提前开发，不受旧“下一里程碑才开工”的全局串行限制。

---

## 6. 开发准备核实（2026-11-28 更新）

- 核实起始基线：本地 `main` 与独立工作区 `parallel-workflow` 的 `guoxiang/parallel-workflow` 分支同为 `f7fa009680a4b404e83e346b531218ca2d9e3fb4`，工作区干净；交付前 rebase/复验基线另见专属报告和交付消息。仓库及适用父目录未发现 AGENTS.md，已阅读 02/03/04/05/06、QUESTIONS 和 PROGRESS。
- 已完成：T-00 工程骨架、T-01（含 Q-002/Q-003 B 的 v0.2 修订）、T-02（Q-004/Q-005 A）、T-03 压制关系；另有编码规范落地记录。依据为 PROGRESS、实际代码/测试及 `f7fa009` 等提交，T-03 记录为专属 245 / 全量 780 测试，不沿用旧草稿状态。
- 截至起始基线，**T-04～T-37 共 34 项尚未验收完成**；T-04 正在开发，T-05/T-07/T-13 已获独立并行授权。本轮仅更新流程与集中登记 Q-006～Q-008 内部接口裁决（协调者明确授权单一写者），不实现或宣称完成任何 T 任务，不改 05、不并发写 PROGRESS，提交后待协调者统一审查合入。
- 后续资源边界：T-23 的真实调用需准确模型/参数、安全配置的凭证、主人确定费用上限及调用授权；T-32 的实际角色验收需素材决定，T-35 另需同版本模型及独立凭证，T-33/T-37 需相应本机工具与舞台。可先做各卡离线/模拟验证，真实验收不足单列，不阻塞当前独立线；dsh 首次配置未完成，本轮可用 Codex。
- 当前无远端配置，`main` 和本轮分支均无 upstream；worker 不自行合 main，协调者按 §1 排队本地合入。未来 push 仍需明确托管主机/仓库、目标分支和发布决定，不自动配置、推送或创建 PR。
- `PatternKind.PASS` 显式字符串建议已评估：`StrEnum.auto()` 的现值就是 `pass`，直接赋字符串会触发当前 Ruff S105；按协调者答复 `内部验收记录` 保留原写法及导入，不新增 lint 豁免、测试或待裁决项，无行为变更。

Q-001 原裁决仍为“待定（P0 按默认值推进，不阻塞）”；以下只列推进边界，不替主人裁决，
Q-002～Q-005 的既有裁决保持不变。

| Q-001 准确待决项（02 §6） | 现阶段安全推进方式 | 主人仍需决定 / 提供的最小信息 |
|---|---|---|
| 规则细节：FR-RULE-03 默认值或某平台规则 | P0 按默认值及已裁决边界实现，规则开关离线测试 | 仅在改变默认地方规则时指定规则口径；当前无需再确认才推进 |
| 正式赛牌组数：10（60 局）或 30（180 局） | bot/模拟赛道验证任意配置；真实小赛 2 牌组是独立验收规模 | 成本测算后决定正式赛数量；不阻塞当前独立线 |
| 推理配置：各家最高档或统一中档 | 合成配置/伪造响应验证透传、记录和缺项拒绝 | 真实运行前确定准确模型 ID 与各家推理参数；不从示例配置推断 |
| 角色形象：VRoid 官方示例或已有定制 VRM | 用占位/替身验证加载、动作、时间轴，不代选实际角色 | T-32 真实素材验收前决定方案及具体素材来源/可用授权 |
| 后续 TTS 提供方：edge-tts / CosyVoice / GPT-SoVITS / 商用 | 既定首版 `macos_say` / `wav_import` 可离线实现和本地验证 | 后续扩展时再选提供方；当前不需购买或注册服务 |

真实调用的安全配置凭证与费用上限是 T-21/T-23/T-35 的额外资源门槛，
不是 Q-001 第六项；不请求在聊天粘贴秘密，不将 CLI 已安装视为 API 访问验证。
