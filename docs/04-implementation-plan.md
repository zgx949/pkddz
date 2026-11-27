# 04 实施计划（v0.1）

> 用途：交给 Codex（或其他编码 agent）**逐个任务**实现。每个任务独立可验收，按编号顺序执行。
> 统筹规则见第 1 节；字段级契约见 `05-interfaces.md`；架构见 `03-architecture.md`。

---

## 1. 协作规则（给编码 agent）

1. **一次只做一个任务**（`T-xx`）。开始前阅读该任务引用的需求编号和契约章节。
2. **不得修改** `docs/` 下的需求和契约；发现矛盾时在 `docs/QUESTIONS.md` 追加问题并停下，由架构师裁决。
3. 每个任务必须带测试；完成标准是该任务的“验收命令”全部通过，且 `uv run pytest` 全绿、`uv run ruff check` 无错误、`uv run mypy src` 无错误。
4. 依赖方向不得反转：`core` 不能 import 其他包；`engine` 不能 import `agents/show/server`（用 `tests/test_layering.py` 强制）。
5. 不引入需求外的第三方依赖；确需引入时写进 `QUESTIONS.md`。
6. 完成后更新 `docs/PROGRESS.md`：任务编号、改动文件、测试数量、遗留问题。
7. 不写真实 API 密钥；涉及真实调用的测试用 `@pytest.mark.live` 标记，默认跳过。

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
- 验收：`uv sync && uv run pytest && uv run ruff check && uv run mypy src`。

### M1 规则引擎（core）

**T-01 牌面与编码** — FR-RULE-06
- `cards.py`：点数索引、具体牌 ID(0–53)↔点数、`CountVec`、`parse(text)`（容错规则见 03 §4）、`to_text(vec)`。
- 测试：往返转换、各种容错写法、非法输入抛 `ParseError`。

**T-02 牌型识别** — FR-RULE-01、FR-RULE-03
- `rules_config.py`（默认值见 FR-RULE-03）、`patterns.py: classify(vec, cfg) -> Move | None`。
- 测试：每种牌型的正例与反例；边界：顺子含 2、`KA2` 连、双王不能当对子带、飞机翅膀含炸弹、`333444` 带 `5556`（翅膀与主牌冲突）等。表驱动测试 ≥ 80 例。

**T-03 压制关系** — FR-RULE-02
- `compare.py: can_beat(move, prev) -> bool`。
- 测试：同型同长、长度不同不可压、炸弹/王炸、小炸被大炸压。

**T-04 合法动作生成** — FR-RULE-04、FR-RULE-05
- `movegen.py: legal_moves(hand, prev, cfg) -> list[Move]`，去重 + 固定排序。
- 测试：手工构造局面的期望集合；hypothesis 性质测试：每个结果都能被 `classify` 识别且 `can_beat(prev)`，并且是手牌子集。
- 性能：`tests/core/test_perf.py` 最坏局面 ≤ 50ms（标记 `perf`）。

**T-05 计分** — FR-RULE-09、FR-RULE-10、FR-STAT-01
- `scoring.py`：正式分（±2/±1）、表演赛倍数（炸弹、王炸、春天、反春）。

**T-06 DouZero 差分测试** — FR-RULE-11、AC-03
- `tests/oracle/`：可选依赖；随机 10,000 个局面对比合法动作集合；差异分类输出到报告，未解释的差异让测试失败。
- 若 DouZero 安装困难，可只引入其 move generator 源文件到 `tests/oracle/vendor/`，保留 Apache-2.0 许可证头。

### M2 比赛引擎（engine + store）

**T-07 事件与状态折叠** — FR-ENG-01、FR-ENG-02、NFR-02
- `events.py`（05 §2 全部事件）、`state.py: fold(events) -> GameState`，每次折叠后做 54 张牌守恒检查。

**T-08 存储层** — 03 §8
- `store/db.py`（建表、WAL、迁移版本号）、`store/repo.py`（追加事件、读事件、幂等表、调用日志）、`redact()`。
- 测试：事务原子性（事件与幂等记录同成同败）；redact 覆盖已知密钥格式。

**T-09 观测与信息隔离** — FR-AGT-05、NFR-03
- `observation.py: build_observation(state, seat)`、`build_referee_view(state)`。
- 测试：序列化后的玩家观测中不出现他家任何牌 ID 和种子（AC-04 的引擎层部分）。

**T-10 GameEngine 提交与判罚** — FR-ENG-03、FR-ENG-05、FR-ENG-08
- `game.py`：`start()`、`submit(seat, turn_id, request_id, text)`、`tool_called()`；锁、幂等、过期、纠正一次、判负。
- 测试：AC-05、AC-06（非法 → 纠正 → 再非法 → 判负；首出不能 PASS）。

**T-11 预算与时钟** — FR-ENG-04、FR-ENG-06
- `budget.py`：比赛时钟（可暂停）、查询/提交分开计数、超时判负；`suspend()/resume()`。用可注入的假时钟做测试。

**T-12 测试 bot 与随机对局** — AC-02、AC-07
- `agents/bots/`：`random_bot`（随机合法动作）、`greedy_bot`（最小可压）、`faulty_bot`（按配置出非法牌/超时）。
- 测试：10,000 局随机对局无异常且守恒（标记 `slow`）；中途“崩溃”（丢弃内存状态）后从 DB 恢复，最终结果与不中断时一致。

### M3 赛事与统计

**T-13 牌组集** — FR-TOUR-01
- `dealset.py`：主种子 → N 个牌组 JSON；规范化序列化后 SHA-256 作为 ID；`pkddz dealset create --seed --count`。

**T-14 轮座** — FR-TOUR-02
- `rotation.py`：6 种排列；测试每名选手地主 2 次、各农民位 2 次。

**T-15 调度器** — FR-TOUR-03 ~ 06
- `config.py`（赛道 YAML，见 05 §6）、`runner.py`（asyncio 并发、按供应商限流、费用上限、断点续跑）；`pkddz run configs/tracks/bot_demo.yaml`。

**T-16 统计** — FR-STAT-01 ~ 05、AC-08
- `scoreboard.py`、`bootstrap.py`（以牌组为单位重采样，固定随机种子）；`pkddz stats <track>` 输出 Markdown/CSV/JSON。

### M4 模型接入

**T-17 统一工具层** — FR-AGT-01、FR-AGT-03
- `agents/tools.py`：5 个工具的 pydantic 参数/返回模型（05 §3）、`dispatch()`、预算计数；`PlayerSession`。

**T-18 Schema 导出** — FR-AGT-02
- `schema_export.py`：→ OpenAI / Anthropic / Gemini / MCP；快照测试（`tests/agents/snapshots/`）。

**T-19 比赛说明与提示词 v1** — FR-AGT-03
- `agents/prompts/v1/`：`system.md`（规则摘要、编码、工具说明、排序不代表优劣、预算说明）、`turn.md`（观测模板）。中文。版本号写入事件。

**T-20 LLM 适配器基类与错误分类** — FR-AGT-04、FR-AGT-07、FR-ENG-06
- `agents/base.py`：驱动循环、文本无工具时提醒一次、`RetryableProviderError` / `AgentFault`、调用日志、费用核算（`configs/pricing.yaml`）。
- 测试：用假供应商（脚本化响应）覆盖：正常、非法后纠正、只说话不调工具、429 重试暂停时钟。

**T-21 三家适配器** — FR-AGT-02、FR-AGT-08
- `openai_agent.py`、`anthropic_agent.py`、`gemini_agent.py`：各用官方 SDK 原生工具调用；启动前配置校验。
- 测试：录制/伪造响应的单测；`@live` 冒烟测试各跑 1 局。

**T-22 MCP Streamable HTTP** — FR-AGT-09、AC-04
- `mcp_server.py` + `server/player_api.py`：[REDACTED_TOKEN] 对应 (game, seat)；与进程内调用共用 `PlayerSession`。
- 测试：用座位 A 的 token 调用全部工具，断言无他家信息；伪造/过期 token 被拒。

**T-23 真实小赛** — AC-09
- `configs/tracks/api_pilot.yaml`：三家各 2 牌组 12 局；产出成本测算报告 `docs/reports/pilot-cost.md`（单局平均 token、费用、耗时、非法率）。**需你提供密钥与费用上限后执行。**

### M5 演出

**T-24 裁判 API 与 WS** — FR-DIR-01、FR-DIR-05
- `server/referee_api.py`（全知视角、赛事列表、事件流）、`server/ws.py`（导演台→舞台广播），裁判 token 独立。

**T-25 时间轴编译** — 03 §7.1
- `show/timeline.py`：事件 → 片段；思考时长压缩；`show/overrides.py`。测试：AC-11（覆盖后事件哈希不变）、同输入同输出。

**T-26 TTS 接口** — FR-TTS-01 ~ 03、FR-TTS-05
- `tts/base.py`、`macos_say.py`（`say -o` → wav）、`wav_import.py`；输出时长 + 20ms 音量包络；按文本哈希缓存。

**T-27 导出** — FR-TTS-04
- `show/export.py`：SRT、分角色音轨（按时间轴拼接）、时间轴 JSON。

**T-28 前端骨架与类型生成**
- `web/`：Vite + React + TS；从后端 JSON Schema 生成 `shared/types.ts`；路由 `/director`、`/stage`。

**T-29 时间轴求值** — FR-STG-07、AC-10
- `web/src/timeline/evaluate.ts`：纯函数；vitest 测试：任意 t 的状态与“从 0 播放到 t”一致。

**T-30 导演台（2D）** — FR-DIR-01 ~ 04
- 三家手牌、历史、跳转、暂停、倍速、切镜头、标记精彩、编辑台词/留白并保存覆盖文件。

**T-31 舞台 2D 叠层** — FR-STG-06
- 先做纯 2D 版舞台（手牌、比分、字幕、计时器、动作提示），1920×1080 固定画布。可以先用它录第一版样片。

**T-32 3D 场景与角色** — FR-STG-01 ~ 05
- R3F 演播厅、牌桌、三个 VRM、7 种动作（`mixer.setTime` 驱动）、口型、镜头预设与过渡、特效。素材写入 `assets/CREDITS.md`。

**T-33 录制样片** — AC-12
- OBS 场景说明 `docs/obs-setup.md`；录一局包含切镜头、暂停解说、结算画面的样片。

### M6 扩展

**T-34 MCP stdio 转接** — FR-AGT-10
**T-35 Claude Code 赛道** — FR-CC-01 ~ 04（隔离配置、工具白名单自检、独立 key）
**T-36 叫分表演赛** — FR-BID-01、FR-BID-02
**T-37 离线逐帧渲染** — FR-STG-08（Playwright + ffmpeg）

---

## 4. 关键路径与并行

```
T-00 → T-01 → T-02 → T-03 → T-04 ─┬─► T-05 ─► T-07 → T-08 → T-09 → T-10 → T-11 → T-12
                                   └─► T-06（可并行）
T-12 → T-13 → T-14 → T-15 → T-16
T-16 → T-17 → T-18 → T-19 → T-20 → T-21 → T-22 → T-23
T-12 → T-24 → T-25 → T-26/T-27 → T-28 → T-29 → T-30 → T-31 → T-32 → T-33
```

M5（演出）在 T-12 完成后即可用 bot 对局数据开工，与 M4 并行。

---

## 5. 架构师检查点

每个里程碑结束由架构师评审：契约是否被遵守、分层测试、覆盖率（core ≥ 95%，engine ≥ 90%）、`PROGRESS.md` 与 `QUESTIONS.md` 是否更新。评审通过才进入下一个里程碑。
