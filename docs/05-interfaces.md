# 05 接口契约（v0.3）

> 本文档是编码 agent 必须遵守的**字段级契约**。修改需经架构师批准并升版本号。
> 所有 JSON 字段使用 snake_case；时间单位毫秒；牌面编码见 §1。

---

## 1. 牌面编码

| 点数 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | J | Q | K | A | 2 | 小王 | 大王 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 字符 | `3` | `4` | `5` | `6` | `7` | `8` | `9` | `T` | `J` | `Q` | `K` | `A` | `2` | `X` | `D` |
| rank 索引 | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12 | 13 | 14 |

- **具体牌 ID**（0–53，仅用于显示和守恒检查）：`id = rank*4 + suit`（rank 0–12，suit 0–3 = ♠♥♣♦）；小王 = 52，大王 = 53。
- **规范文本**：点数升序排列的字符串，如 `"33345"`；不出为 `"PASS"`。
- **parse 容错（v0.2，Q-002/Q-003 B）**：不区分大小写；`10`→`T`；`小王`/`BJ`/`x`→`X`；`大王`/`RJ`/`d`→`D`；`过`/`不出`/`pass`→`PASS`，完整别名均保留。
- **分隔符**：接受英文逗号 `,`、全角逗号 `，`、顿号 `、` 和既有空白（含制表符、换行、全角空格），可混用、重复或出现在文本首尾。
- **完整 token 边界**：分隔符只在完整牌面或别名 token 之间生效；不得先删除分隔符再拼接别名。`3，4`、`3、4`、`10，BJ、RJ` 可解析；`1 0`、`B,J`、`P A S S`、`小 王` 等拆开的别名抛 `ParseError`。
- **相邻 token 与校验**：完整牌面及别名仍可相邻无分隔，如 `3334`、`10BJRJ`、`小王大王`；PASS 及其别名必须独占整个动作，不可重复或与牌面混合。空输入、未知字符及超物理张数仍抛 `ParseError`。

---

## 2. 事件（engine/events.py）

公共字段：`game_id: str`、`seq: int`（局内从 0 开始单调递增）、`type: str`、`ts: str`（ISO-8601 UTC）、`game_clock_ms: int`。

| type | payload 字段 |
|---|---|
| `GameCreated` | `deal_id`, `dealset_id`, `perm_idx`(0–5), `seat_map: {"0":agent_id,"1":...,"2":...}`, `rules_version`, `rules_config`, `prompt_version` |
| `Dealt` | `hands: [[id...],[id...],[id...]]`（地主手牌已含底牌，20/17/17）, `bottom: [id,id,id]`, `landlord_seat: 0` |
| `TurnStarted` | `turn_id`, `seat`, `lead: bool`, `prev_move: Move\|null`, `prev_seat: int\|null`, `deadline_ms`, `budget: Budget` |
| `ToolCalled` | `turn_id`, `seat`, `tool`, `args`, `ok: bool`, `ms` |
| `ActionRejected` | `turn_id`, `seat`, `request_id`, `raw`, `reason_code`, `message`, `attempts_left` |
| `ActionPlayed` | `turn_id`, `seat`, `request_id`, `move: Move`, `card_ids: [int]`, `taunt\|null`, `emotion\|null`, `reason\|null` |
| `TurnSuspended` | `turn_id`, `cause`（`provider_error`/`manual`/`budget_exhausted_tournament`）, `detail` |
| `TurnResumed` | `turn_id` |
| `GameFinished` | `winner_side`（`landlord`/`farmers`）, `scores: [int,int,int]`（按座位）, `bombs: int`, `rockets: int`, `spring: bool`, `anti_spring: bool` |
| `GameForfeited` | `fault_seat`, `fault_agent`, `cause`（`illegal_twice`/`timeout`/`tool_budget`/`no_submit`）, `winner_side`, `scores` |

**Move**：
```json
{"kind": "triple_with_single", "main_rank": 0, "length": 1, "text": "3334"}
```
`kind` 枚举（也是 FR-RULE-05 的排序顺序）：
`pass`, `single`, `pair`, `triple`, `triple_with_single`, `triple_with_pair`, `straight`, `pair_straight`, `plane`, `plane_with_singles`, `plane_with_pairs`, `four_with_two_singles`, `four_with_two_pairs`, `bomb`, `rocket`。
`length` = 顺子张数 / 连对对数 / 飞机三张组数；其他牌型为 1。

**Budget**：
```json
{"time_left_ms": 118000, "queries_left": 16, "submits_left": 2}
```

---

## 3. 玩家工具

所有工具**没有座位参数**，座位由凭证确定。每次工具调用（包括失败的）都会写 `ToolCalled` 事件，并扣除预算。

### 3.1 `get_rules`
- 参数：`{}`
- 返回：`{"rules_version", "rules_config", "scoring": "正式赛：地主 ±2，农民各 ±1，不计倍数", "budget_policy", "text": "<中文规则说明>"}`

### 3.2 `get_observation`
- 参数：`{}`
- 返回 **Observation**：
```json
{
  "game_id": "g_...",
  "turn_id": 17,
  "my_seat": 1,
  "my_role": "farmer",
  "landlord_seat": 0,
  "teammate_seat": 2,
  "my_hand": "3345789TJQQK2",
  "bottom_cards": "5JD",
  "cards_left": {"0": 12, "1": 13, "2": 9},
  "is_my_turn": true,
  "must_lead": false,
  "last_move": {"seat": 0, "kind": "pair", "text": "99"},
  "history": [{"turn_id": 1, "seat": 0, "text": "345678", "kind": "straight"}],
  "budget": {"time_left_ms": 95000, "queries_left": 14, "submits_left": 2}
}
```
- `history` 包含所有座位的 PASS；**不包含**台词、表情、理由（FR-AGT-06）。
- 不是自己回合时 `is_my_turn=false`，仍可查询（但只有在自己回合内的调用计入预算；非本回合的查询每局限 10 次，防止刷调用）。

### 3.3 `list_legal_actions`
- 参数：`{"kind": "<可选，Move.kind>", "page": 1, "page_size": 50}`（`page_size` ≤ 200）
- 返回：`{"total": 312, "page": 1, "page_size": 50, "order_note": "按牌型、主牌点数、带牌点数升序排列，顺序不代表优劣", "actions": [{"kind":"single","text":"3"}, ...], "kinds_summary": {"single": 11, "pair": 4, ...}}`

### 3.4 `get_card_counter`
- 参数：`{}`
- 返回：
```json
{
  "played":           {"3": 2, "4": 0, ..., "X": 0, "D": 1},
  "unseen_by_me":     {"3": 1, "4": 3, ..., "X": 1, "D": 0},
  "note": "unseen_by_me = 54 − 我的手牌 − 已出牌，是两名对手合计（含队友）的剩余"
}
```
- 只基于公开信息和自己的手牌计算；底牌已公开，归入地主手牌或已出牌。

### 3.5 `submit_action`
- 参数：
```json
{
  "turn_id": 17,
  "request_id": "<客户端生成，≤64 字符>",
  "cards": "99" ,
  "taunt": "这对九你接得住？",
  "emotion": "smug",
  "reason": "留着炸弹，先压对子"
}
```
  - `cards`：牌面文本或 `"PASS"`；`taunt` ≤ 30 字、`reason` ≤ 40 字，超长截断；`emotion` 枚举：`neutral`, `thinking`, `smug`, `shocked`, `happy`, `sad`, `angry`。
  - LLM 适配器可自动补 `turn_id` 和 `request_id`（模型漏填时用当前回合 + 生成 UUID），MCP 客户端必须自己填。
- 成功：`{"ok": true, "move": Move, "game_over": false}`
- 失败：`{"ok": false, "reason_code": "CANNOT_BEAT", "message": "上家出的是对子 99，你出的 88 压不过", "attempts_left": 1}`

### 3.6 错误码

| reason_code | 含义 | 计入非法次数 |
|---|---|---|
| `PARSE_ERROR` | 牌面无法解析 | 是 |
| `NOT_IN_HAND` | 手里没有这些牌 | 是 |
| `INVALID_PATTERN` | 不是合法牌型 | 是 |
| `CANNOT_BEAT` | 压不过上家 | 是 |
| `MUST_PLAY` | 首出不能 PASS | 是 |
| `STALE_TURN` | `turn_id` 不是当前回合 | 否 |
| `NOT_YOUR_TURN` | 不是你的回合 | 否 |
| `DUPLICATE` | 同一 `request_id` 已处理（返回原结果，附此标记） | 否 |
| `BUDGET_EXHAUSTED` | 预算已耗尽 | — |
| `GAME_OVER` | 本局已结束 | 否 |

---

## 4. HTTP 接口（server/）

### 4.1 玩家（`Authorization: Bearer <player_token>`）
| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/player/tools/{tool_name}` | body 为工具参数，返回工具结果 |
| GET | `/player/tools` | 工具列表（JSON Schema） |
| — | `/mcp` | MCP Streamable HTTP 端点，暴露同样 5 个工具 |

player_token：`secrets.token_urlsafe(32)`，库中只存 SHA-256；与 (game_id, seat) 绑定；局结束即失效。

### 4.2 裁判（`Authorization: Bearer <referee_token>`，启动时从 `.env` 读取）
| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/referee/tracks` | 赛道列表与进度 |
| GET | `/referee/games?track_id=` | 局列表 |
| GET | `/referee/games/{id}` | RefereeView：三家手牌、底牌、历史、预算、选手配置 |
| GET | `/referee/games/{id}/events?from_seq=` | 事件列表 |
| POST | `/referee/games/{id}/suspend` · `/resume` | 人工暂停/恢复 |
| GET | `/referee/games/{id}/timeline` | 最终时间轴（基础 + 覆盖） |
| PUT | `/referee/games/{id}/overrides` | 保存覆盖文件 |
| GET | `/media/audio/{hash}.wav` | 缓存音频（舞台可匿名访问，仅限本机） |

### 4.3 WebSocket `/ws/sync`
- 导演台 → 服务端 → 舞台广播：
```json
{"type": "playhead", "game_id": "g_...", "timeline_rev": 3, "playing": true, "t_ms": 42350, "rate": 1.0, "sent_at": 1764225600000}
{"type": "camera_override", "camera": "closeup_1"}
{"type": "load", "game_id": "g_...", "timeline_rev": 3}
```
- 服务端 → 导演台：`{"type": "event", "game_id", "event": {...}}`（实时对局时推送新事件）。

---

## 5. 时间轴（show/）

```json
{
  "game_id": "g_...",
  "rev": 3,
  "duration_ms": 312000,
  "seats": [{"seat": 0, "agent_id": "gpt", "display_name": "GPT", "character": "vroid_a", "voice": "tingting"}, ...],
  "clips": [
    {"id": "e12:anim:0", "event_seq": 12, "track": "anim:0", "start_ms": 41000, "duration_ms": 600, "payload": {"anim": "play_card"}},
    {"id": "e12:audio:0", "event_seq": 12, "track": "audio:0", "start_ms": 41200, "duration_ms": 1800, "payload": {"src": "/media/audio/ab12.wav", "envelope": "/media/audio/ab12.env.json"}},
    {"id": "e12:subtitle", "event_seq": 12, "track": "subtitle", "start_ms": 41200, "duration_ms": 1800, "payload": {"seat": 0, "text": "这对九你接得住？"}},
    {"id": "e12:camera", "event_seq": 12, "track": "camera", "start_ms": 40800, "duration_ms": 2500, "payload": {"preset": "closeup_0", "transition_ms": 300}}
  ],
  "markers": [{"t_ms": 41000, "label": "春天预警", "kind": "highlight"}]
}
```

- `track` 枚举：`camera`, `anim:0|1|2`, `fx`, `overlay`, `subtitle`, `audio:0|1|2`, `sfx`, `pause`（解说留白）。
- `overlay` 片段的 payload 是该时刻的完整牌桌快照（三家手牌文本、剩余张数、上一手、比分），便于 `evaluate` 做纯函数求值。
- `anim` 枚举：`idle`, `think`, `play_card`, `smug`, `shocked`, `win`, `lose`。
- `fx` 枚举：`bomb`, `rocket`, `plane`, `spring`, `alert_two`, `alert_one`。
- `camera.preset` 枚举：`wide`, `top`, `closeup_0`, `closeup_1`, `closeup_2`。

**覆盖文件** `data/overrides/<game_id>.json`：
```json
{
  "base_rev": 1,
  "edits": [
    {"event_seq": 12, "op": "set_camera", "preset": "top"},
    {"event_seq": 12, "op": "set_taunt", "text": "……"},
    {"event_seq": 12, "op": "insert_pause", "after": true, "duration_ms": 4000},
    {"event_seq": 30, "op": "slowmo", "rate": 0.5},
    {"event_seq": 8,  "op": "set_think_ms", "duration_ms": 2500},
    {"event_seq": 30, "op": "add_marker", "label": "神来之笔"}
  ]
}
```

---

## 6. 配置文件

### 6.1 选手 `configs/agents/<id>.yaml`
```yaml
id: gpt
display_name: GPT
provider: openai            # openai | anthropic | gemini | bot | mcp_external
model_id: "<必须填写准确模型 ID>"
params:
  reasoning_effort: medium  # 按供应商语义，原样记录
  max_output_tokens: 4096
prompt_version: v1
api_key_env: OPENAI_API_KEY
concurrency: 2
character: vroid_a
voice: {provider: macos_say, voice_id: Tingting}
```

### 6.2 赛道 `configs/tracks/<id>.yaml`
```yaml
id: api_main
name: API 主赛
dealset: data/dealsets/<sha256>.json
agents: [gpt, claude, gemini]
rules: configs/rules/default.yaml
budget: {turn_time_ms: 120000, queries: 16, submits: 2}
retry: {max_attempts: 5, backoff_base_ms: 2000, backoff_max_ms: 60000}
cost_cap_usd: 50
max_parallel_games: 3
```

### 6.3 规则 `configs/rules/default.yaml`
```yaml
version: r1
kicker_same_rank_as_main: false
plane_wings_allow_bomb_cards: false
allow_four_with_two: true
allow_rocket_as_pair_kicker: false
```

### 6.4 价格 `configs/pricing.yaml`
```yaml
# 单位：USD / 百万 token；需人工核对官方价格后填写
"<model_id>": {input: 0.0, output: 0.0, cached_input: 0.0}
```

---

## 7. JSONL 导出格式

`data/exports/<track_id>/<game_id>.jsonl`

- 第 1 行：`{"type":"meta", "game_id", "track_id", "dealset_id", "rules_version", "rules_config", "prompt_version", "agents": {seat: {id, provider, model_id, params}}, "exported_at"}`
- 后续行：`{"type":"event","event":完整 wire Event}` 与 `{"type":"llm_call", "turn_id", "seat", "request", "response", "usage", "cost_usd", "latency_ms", "error"}`，按时间顺序交错；内层 `event` 完整遵循 §2，保留自身 `type` 和所有字段，不展平。
- 事件行示例：`{"type":"event","event":{"game_id":"g_example","seq":12,"type":"TurnResumed","ts":"2026-11-28T00:00:00Z","game_clock_ms":42000,"turn_id":3}}`。
- 所有内容经过 `redact()`。
