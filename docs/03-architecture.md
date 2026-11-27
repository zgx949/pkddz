# 03 架构设计（v0.1）

> 依据：`02-requirements.md`。本文档描述模块边界、数据流、数据模型和关键时序；接口字段级契约见 `05-interfaces.md`。

---

## 1. 总体分层

```
┌──────────────────────────────────────────────────────────────────┐
│  展示层 (web/, React + TS + R3F)                                 │
│   ┌──────────────┐  WebSocket  ┌──────────────────────────────┐  │
│   │ 导演台 /director│◄──────────►│ 舞台 /stage (1920×1080, OBS) │  │
│   └──────┬───────┘             └──────────────┬───────────────┘  │
└──────────┼────────────────────────────────────┼──────────────────┘
           │ REST / WS (裁判权限)                │ 只读时间轴
┌──────────▼────────────────────────────────────▼──────────────────┐
│  服务层 (server/, FastAPI)                                       │
│   referee_api   player_api(+MCP)   timeline_api   media_api      │
└──────┬───────────────┬──────────────────┬──────────────┬─────────┘
       │               │                  │              │
┌──────▼─────┐  ┌──────▼──────┐   ┌───────▼──────┐ ┌─────▼──────┐
│ tournament │  │ agents      │   │ show         │ │ tts        │
│ 赛事调度   │─►│ 选手适配器  │   │ 时间轴编译   │ │ 语音提供方 │
└──────┬─────┘  └──────┬──────┘   └───────▲──────┘ └────────────┘
       │               │ 工具调用          │ 事件
┌──────▼───────────────▼───────────────────┴──────────────────────┐
│  engine 比赛引擎：状态机 / 回合 / 预算 / 判罚 / 事件写入        │
└──────┬───────────────────────────────────────────────────────────┘
       │ 纯函数调用
┌──────▼──────────┐        ┌────────────────────────────────────┐
│ core 规则引擎   │        │ store：SQLite（事件、局、调用日志）│
│ 无 IO、无随机   │        │ + JSONL 导出                       │
└─────────────────┘        └────────────────────────────────────┘
```

**依赖方向严格单向**：`core ← engine ← {tournament, agents, show} ← server ← web`。`core` 不依赖任何其他包；`engine` 不知道模型、UI 的存在。

---

## 2. 核心设计决策

| 编号 | 决策 | 理由 |
|---|---|---|
| D1 | **事件溯源**：事件表是唯一事实来源，状态由事件折叠得到 | 回放、跳转、恢复、审计、演出分离都依赖它 |
| D2 | **规则引擎为纯函数**，内部表示用 15 维点数计数向量 | 确定性、易测试、合法动作生成快 |
| D3 | **比赛与演出彻底分离**：`show` 只读事件，产出时间轴，时间轴可被覆盖文件修改 | 改镜头/台词/配音不影响结果（AC-11） |
| D4 | **一份工具定义，多协议适配** | 各模型能力一致，公平 |
| D5 | **选手适配器是“驱动循环”**：服务端主动调用模型 API，模型通过工具回调 engine | API 选手无需自己维护连接；MCP 选手则由外部客户端驱动，走同一个 `PlayerSession` |
| D6 | **舞台状态 = f(timeline, t)** | 支持任意跳转与逐帧离线渲染 |
| D7 | **单进程 + asyncio**，SQLite WAL 模式 | 本机场景足够，部署简单；局间并发靠 asyncio |

---

## 3. 目录结构

```
pkddz/
├── docs/                       # 本系列文档
├── pyproject.toml              # uv 管理，Python 3.12+
├── src/pkddz/
│   ├── core/                   # 规则引擎（P0）
│   │   ├── cards.py            # 点数编码、牌面解析、计数向量
│   │   ├── patterns.py         # 牌型识别 classify()
│   │   ├── compare.py          # 压制关系 can_beat()
│   │   ├── movegen.py          # 合法动作生成 + 固定排序
│   │   ├── rules_config.py     # 规则开关（FR-RULE-03）
│   │   └── scoring.py          # 正式积分 / 表演赛倍数
│   ├── engine/                 # 比赛引擎（P0）
│   │   ├── events.py           # 事件类型定义（pydantic）
│   │   ├── state.py            # GameState + fold(events)
│   │   ├── game.py             # GameEngine：提交、校验、判罚
│   │   ├── budget.py           # 回合计时与调用计数
│   │   └── observation.py      # 按座位生成观测（信息隔离唯一出口）
│   ├── tournament/             # 赛事调度（P0）
│   │   ├── dealset.py          # 牌组集生成与哈希
│   │   ├── rotation.py         # 六次轮座
│   │   ├── runner.py           # 调度、并发、断点续跑、费用上限
│   │   └── config.py           # 赛道 YAML
│   ├── stats/                  # 统计（P0）
│   │   ├── scoreboard.py
│   │   └── bootstrap.py
│   ├── agents/                 # 选手（P0 bot / P1 LLM）
│   │   ├── base.py             # Agent 协议、PlayerSession
│   │   ├── tools.py            # 统一工具定义与分发
│   │   ├── schema_export.py    # → OpenAI / Anthropic / Gemini / MCP
│   │   ├── prompts/            # 版本化比赛说明 v1.md …
│   │   ├── bots/               # random_bot, greedy_bot, faulty_bot
│   │   ├── openai_agent.py
│   │   ├── anthropic_agent.py
│   │   ├── gemini_agent.py
│   │   └── mcp_server.py       # Streamable HTTP（P1）+ stdio 转接（P3）
│   ├── show/                   # 演出（P2）
│   │   ├── timeline.py         # 事件 → 时间轴片段
│   │   ├── overrides.py        # 导演编辑覆盖
│   │   └── export.py           # SRT、分轨音频、时间轴 JSON
│   ├── tts/                    # 语音（P2）
│   │   ├── base.py             # TTSProvider 接口
│   │   ├── macos_say.py
│   │   └── wav_import.py
│   ├── store/
│   │   ├── db.py               # SQLite 连接、迁移
│   │   ├── repo.py             # 事件/局/调用日志读写
│   │   └── export_jsonl.py
│   ├── server/
│   │   ├── app.py              # FastAPI 入口
│   │   ├── referee_api.py      # 裁判：全知视角、赛事控制
│   │   ├── player_api.py       # 玩家：凭证鉴权
│   │   └── ws.py               # 导演台 ⇄ 舞台同步
│   └── cli.py                  # pkddz dealset/run/stats/export/serve
├── tests/
│   ├── core/ engine/ tournament/ stats/ agents/ show/
│   └── oracle/                 # DouZero 差分测试（可选依赖）
├── web/                        # Vite + React + TS（P2）
│   └── src/
│       ├── director/           # 导演台
│       ├── stage/              # 舞台：R3F 场景、VRM、特效、叠层
│       ├── timeline/           # 时间轴求值 evaluate(timeline, t)
│       └── shared/             # 类型（由后端 JSON Schema 生成）
├── assets/                     # VRM、动作、音效；CREDITS.md
├── configs/                    # tracks/*.yaml, agents/*.yaml, rules/*.yaml
└── data/                       # 运行时：pkddz.db、dealsets/、exports/、audio_cache/（gitignore）
```

---

## 4. 规则引擎（core）

- **点数索引**：`3..A,2,X,D → 0..14`。手牌表示为 `tuple[int, ...]` 长度 15 的计数向量（每格 0–4，王格 0–1）。显示层另外保存带花色的具体牌 ID（0–53）。
- **Move**：`Move(kind: PatternKind, main_rank: int, length: int, cards: CountVec)`，`PASS` 为特殊值。
- **classify(cards) -> Move | None**：识别牌型，不合法返回 None。
- **can_beat(move, prev) -> bool**。
- **legal_moves(hand, prev, cfg) -> list[Move]**：按牌型族生成 → 过滤 `can_beat` → 去重 → 固定排序（FR-RULE-05）。
- **parse(text) -> CountVec**：容错（大小写、空格、`10`→`T`、`小王/大王`、`BJ/RJ`）。
- 性能：计数向量上枚举组合，翅膀用组合数学生成，避免排列爆炸。最坏情况目标 ≤ 50ms。

---

## 5. 比赛引擎（engine）

### 5.1 事件类型

| 事件 | 关键字段 |
|---|---|
| `GameCreated` | game_id, deal_id, seat_map(seat→agent_id), rules_version, prompt_version |
| `Dealt` | hands[3]（具体牌 ID）, bottom[3], landlord_seat |
| `TurnStarted` | turn_id, seat, lead(bool), prev_move, deadline_ms, budget |
| `ToolCalled` | turn_id, seat, tool, args, result_digest, ms |
| `ActionRejected` | turn_id, seat, request_id, raw, reason_code, attempts_left |
| `ActionPlayed` | turn_id, seat, request_id, move, cards(具体牌 ID), taunt, emotion, reason |
| `TurnSuspended / TurnResumed` | turn_id, cause |
| `GameFinished` | winner_side, scores[3], spring, bombs |
| `GameForfeited` | fault_seat, fault_agent, cause, scores[3] |

事件带 `seq`（局内单调）、`ts`（墙钟）、`game_clock_ms`（比赛时钟，平台故障期间不走）。

### 5.2 状态与并发控制

- `GameState = fold(events)`；`GameEngine` 内存缓存当前状态，每次写事件后增量更新。
- 每局一把 `asyncio.Lock`；`submit_action` 在锁内完成“校验 turn_id → 查 request_id 幂等表 → 规则校验 → 写事件（单事务）”。
- 幂等表 `action_requests(game_id, request_id) → response_json`，与事件同事务写入。

### 5.3 信息隔离

`observation.py` 是**玩家可见数据的唯一出口**。player_api、MCP、LLM 适配器全部经由 `build_observation(state, seat)`；裁判视角走 `build_referee_view(state)`，只挂在 referee_api，并用独立 token 鉴权。测试 AC-04 针对这两个函数及所有玩家路由做负向断言（序列化后搜索他家牌 ID）。

---

## 6. 选手接入（agents）

```
             ┌─────────────── PlayerSession(game_id, seat, credential) ───────────────┐
             │  tools.dispatch(name, args) → engine (带预算计数)                       │
             └──────▲───────────────────────────────▲──────────────────────────────────┘
                    │ 进程内调用                      │ HTTP (Bearer token)
   ┌────────────────┴──────────┐          ┌────────────┴─────────────┐
   │ LLM 适配器（驱动循环）    │          │ MCP Server (Streamable)  │
   │ OpenAI / Anthropic / Gemini│          │ ← 外部客户端 (Claude Code)│
   └───────────────────────────┘          └──────────────────────────┘
```

**驱动循环（API 选手，每回合）**：
1. `TurnStarted` → 适配器组装消息：系统提示词（版本化）+ 局内历史 + 本回合完整观测。
2. 调用模型 API（原生工具定义），收到工具调用 → `dispatch` → 结果回填 → 继续，直到 `submit_action` 被接受或预算耗尽。
3. 模型只输出文本不调工具：提醒一次（计入调用次数），仍不提交按“未提交动作”处理。
4. 供应商错误分类：`RetryableProviderError`（网络/429/5xx/overloaded）→ 暂停比赛时钟、退避重试；`AgentFault`（非法动作/超时/预算耗尽）→ 判罚流程。

**schema_export**：工具以 pydantic 模型定义参数 → JSON Schema → 分别包装为 OpenAI `tools[].function`、Anthropic `tools[].input_schema`、Gemini `function_declarations`、MCP `tools/list`。

**费用核算**：`configs/pricing.yaml` 维护每模型单价，按实际 usage 计算；单价需人工核对后填写。

---

## 7. 演出层（show + web）

### 7.1 时间轴

```
events ──compile──► base timeline ──apply overrides──► final timeline ──► stage.evaluate(t)
```

- 片段 `Clip { id, event_seq, start_ms, duration_ms, track, payload }`，track 包括：`camera`、`anim:<seat>`、`fx`、`overlay`、`subtitle`、`audio:<seat>`、`sfx`。
- 编译规则示例：`ActionPlayed` → 出牌动作 0.6s + 牌飞出 0.4s + 台词音频（时长由 TTS 决定）+ 字幕；炸弹额外 `fx:bomb` 1.5s 和镜头切换。
- 真实思考时长压缩成 `think_ms = clamp(log(real_ms), 0.8s, 3s)`，可被覆盖文件修改。
- 覆盖文件 `overrides/<game_id>.json`：按 `event_seq` 修改镜头、台词、延时、慢放、插入解说留白。**不修改事件**。
- 每个片段的 key 是 `event_seq + track`，事件本身不变，所以覆盖文件可以稳定地对应到片段。

### 7.2 前端

- `timeline/evaluate.ts`：纯函数，输入时间轴 + t，输出 `StageState`（各角色动作与归一化进度、镜头、手牌、叠层、正在播放的音频与偏移）。
- 舞台：R3F 场景；`@pixiv/three-vrm` 加载角色；动作用 VRMA/Mixamo 重定向的 AnimationClip，`mixer.setTime()` 按状态设置（不依赖实时 delta，保证可跳转）。
- 口型：TTS 产出 20ms 粒度的音量包络，`evaluate` 取样后映射到 `aa` 表情权重。
- 同步：导演台是唯一时钟源，通过 WS 广播 `{playing, t, rate, timeline_rev}`；舞台本地插值，偏差 > 100ms 时校正。
- 离线渲染（P3）：`?render=1` 关闭本地时钟，暴露 `window.__seek(t)`，Playwright 逐帧截图，ffmpeg 合成。

---

## 8. 数据模型（SQLite）

```sql
dealsets(id TEXT PK, seed TEXT, count INT, rules_version TEXT, json TEXT, created_at)
deals(id TEXT PK, dealset_id, idx INT, hands_json, bottom_json, landlord_seat INT)
agents(id TEXT PK, provider, model_id, params_json, prompt_version, config_hash)
tracks(id TEXT PK, name, dealset_id, agent_ids_json, config_json)
games(id TEXT PK, track_id, deal_id, perm_idx INT, seat_map_json,
      status, result_json, started_at, finished_at)
events(game_id, seq INT, type, payload_json, ts, game_clock_ms, PRIMARY KEY(game_id, seq))
action_requests(game_id, request_id, response_json, PRIMARY KEY(game_id, request_id))
llm_calls(id PK, game_id, turn_id, seat, agent_id, request_json, response_json,
          input_tokens, output_tokens, cost_usd, latency_ms, error)
credentials(token_hash PK, game_id, seat, expires_at)
```

- WAL 模式；`events` 只追加；`games.status` 为派生缓存，可由事件重建。
- 写入前通过 `redact()` 过滤密钥（匹配 `sk-`、`AIza` 等前缀和已加载密钥的明文）。
- JSONL 导出：每局一个文件，每行一个事件 + 相关 `llm_calls`，首行为元数据（规则/提示词版本、模型配置、dealset 哈希）。

---

## 9. 关键时序

### 9.1 提交动作
```
Agent ─submit_action(turn_id, request_id, cards)─► PlayerSession
  → lock(game)
  → request_id 已存在？ 是 → 返回缓存结果
  → turn_id ≠ 当前？ 是 → STALE_TURN
  → parse/classify/can_beat
      失败 → ActionRejected(attempts_left−1)；attempts_left<0 → GameForfeited
      成功 → ActionPlayed → (出完? GameFinished : TurnStarted(next))
  → 同一事务写 events + action_requests
  → unlock，广播 WS
```

### 9.2 崩溃恢复
启动时扫描 `games.status IN (PLAYING, SUSPENDED)` → 重放事件得到状态 → 当前回合计时从 `game_clock_ms` 继续 → 适配器以“局内历史 + 当前观测”重建会话（LLM 历史从 `llm_calls` 恢复）。

---

## 10. 技术选型

| 领域 | 选型 |
|---|---|
| Python | 3.12+，uv，pydantic v2，FastAPI，uvicorn，aiosqlite，typer，pytest + hypothesis |
| LLM SDK | `openai`、`anthropic`、`google-genai`（官方 SDK） |
| MCP | 官方 `mcp` Python SDK（Streamable HTTP） |
| 前端 | Vite、React 18、TypeScript、@react-three/fiber、drei、@pixiv/three-vrm、zustand |
| 测试对拍 | DouZero（可选依赖组 `oracle`） |
| 离线渲染 | Playwright + ffmpeg |

---

## 11. 风险登记

| 风险 | 影响 | 缓解 |
|---|---|---|
| 模型频繁非法出牌 | 比赛无聊、判负多 | 首条消息附完整观测 + 允许直接提交牌面 + 结构化拒绝原因 |
| token 成本超预期 | 无法完成正式赛 | P1 先跑 2 牌组测算；费用上限硬停 |
| 供应商限流 | 进度慢 | 按供应商限制并发，平台故障暂停时钟 |
| VRM 动作重定向质量差 | 画面廉价 | 先用 VRoid 官方 VRMA 动作，后续再找动作素材 |
| 浏览器渲染掉帧 | 录制质量 | 离线渲染备用（D6 保证可行） |
| 规则争议 | 观众质疑 | 规则配置公开，视频中展示规则卡 |
