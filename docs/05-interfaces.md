# 05 接口契约（v0.7）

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
- 成功与失败响应外层均定义可选布尔字段 `duplicate`，语义缺省为 `false`，不列入
  `required`，绝不输出 `null`。新字段的 JSON Schema 片段如下，原有字段及必填规则不变：

```json
{
  "properties": {
    "duplicate": {"type": "boolean", "default": false}
  }
}
```

- **确定性输出规则（Q-018）：** 所有非重放响应一律省略 `duplicate`，不输出
  `"duplicate": false`；包括首次成功、首次进入回合的规则/预算失败及全部未缓存预检失败。
  仅可信 owner 的持久幂等命中（T-10 `SubmissionResult.duplicate == True`）在首次持久响应的
  **副本**外层附加 `"duplicate": true`，其余原始字段逐键保留；不得覆盖 `ok`、`reason_code`、
  `move`、`game_over`、`message` 或 `attempts_left`。
- 原成功重放仍为成功，原失败重放保留首次规则错误（`PARSE_ERROR`、`NOT_IN_HAND`、
  `INVALID_PATTERN`、`CANNOT_BEAT`、`MUST_PLAY`）或 `BUDGET_EXHAUSTED` 原因及原非法机会数，
  绝不用 `DUPLICATE` 替换原 `reason_code`。以下为成功与失败重放的完整示例；其首次缓存
  分别是移除 `duplicate` 后的原对象：

```json
{
  "ok": true,
  "move": {"kind": "pair", "main_rank": 6, "length": 1, "text": "99"},
  "game_over": false,
  "duplicate": true
}
```

```json
{
  "ok": false,
  "reason_code": "CANNOT_BEAT",
  "message": "上家出的是对子 99，你出的 88 压不过",
  "attempts_left": 1,
  "duplicate": true
}
```

- 仅在工具适配层的对外副本上加标记，不改 T-10 `action_requests` 首次持久缓存，不追加
  `ToolCalled` / `ActionRejected`，不扣 `TurnBudget` 或非法机会。保持 Q-016：可信 owner 命中
  优先于 `GAME_OVER` / `STALE_TURN` / `NOT_YOUR_TURN` / `SUSPENDED`。
- 未缓存的 `GAME_OVER` / `STALE_TURN` / `NOT_YOUR_TURN` 预检失败不入幂等缓存；同 ID 再次
  提交仍走实时预检并省略 `duplicate`。跨 seat 猜中他人 ID 只返回自身
  `NOT_YOUR_TURN` 拒绝（`ok=false`、`attempts_left=0`），省略 `duplicate`，不泄露他人原响应。
- Pydantic 若定义 `duplicate: bool = False`，应按条件显式排除该字段（非重放时
  `exclude={"duplicate"}`），不要泛用 `exclude_defaults=True`，以免误删带默认值的必填字段
  （如 `ok`）。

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
| `DUPLICATE` | 可信 owner 重放返回原结果时，按 §3.5 仅附外层 `"duplicate": true`；不是覆盖原 `reason_code` 的错误码 | 否 |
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
| GET | `/media/audio/{hash}.env.json` | 缓存音频20ms包络JSON（舞台可匿名访问，仅限本机） |

**Q-021 覆盖发布 503 与隔离边界（v0.7）：** Gemini `msg_6c308312ae8f`
（答 `msg_e3fe52da6651`）仅批准以下覆盖发布故障语义。维持 HTTP 503 与 `{detail: str}`
响应形状，仅增加唯一静态 detail 值，不加状态字段，不泄漏密钥或本机路径。

普通覆盖发布故障响应：

```json
{"detail": "Resource unavailable"}
```

发布结果不确定或该局已处于下述隔离态的响应：

```json
{"detail": "Override publication outcome uncertain"}
```

| 情形 | 覆盖发布相关 HTTP 503 的 detail | 该局运行时隔离 |
|---|---|---|
| A：发布前失败，确证未发布 | `Resource unavailable` | 不触发不确定隔离 |
| B：os.replace 已改变目录项，发布 dir fsync 失败，回滚 replace / unlink 本身失败 | `Override publication outcome uncertain` | 立即隔离 |
| C：os.replace 已改变目录项，发布 dir fsync 失败，无法核验恢复到旧状态 | `Override publication outcome uncertain` | 立即隔离 |
| D：发布 dir fsync 失败，回滚 replace / unlink 成功且可见旧版本已核验恢复；首次发布则核验目标不存在 | `Resource unavailable` | 不触发不确定隔离 |
| E：D 的可见恢复已核验，仅回滚后的 dir fsync 失败 | `Resource unavailable` | 不触发运行时隔离，但按下文留证/保留备份 |
| F：后续请求命中进程内隔离集合 | `Override publication outcome uncertain` | 该局 GET timeline / PUT overrides 均 fail-closed |
| G：后续请求检查到内部标记存在、损坏或不可读 | `Override publication outcome uncertain` | 该局 GET timeline / PUT overrides 均 fail-closed，跨重启检查 |

新 detail 仅用于 B/C 的发布后不确定分支，以及该局 F/G 后续受影响请求；普通 detail 仅用于
确证未发布，或回滚成功并核验当前可见旧版本/首次不存在已恢复。可见恢复指当前目录确实
回到旧 inode（首次发布则目标不存在），不能把未经核验的回滚尝试当作已恢复。

隔离严格按 game_id：后续 `GET /referee/games/{id}/timeline` 和
`PUT /referee/games/{id}/overrides` 统一返回上述不确定 503；绝不写 events 表，不造新
timeline rev，不影响其它 game_id，也不影响该局裁判其它只读查询（如 games/{id}、events）。

进入不确定分支立即把 game_id 登记到进程内隔离集合；即使持续 EIO 令标记写失败，当前进程
仍不放行。同覆盖目录保留最小无秘密的内部持久标记（例如经安全 game_id 校验的
`data/overrides/<game_id>.uncertain.json`），以 temp + fsync + replace + dir fsync 尽力落盘，
仅存局标识、不确定原因、备份有无、记录时间等最小事实 JSON，同时保留已有备份、绝不删除。
每次处理该局 GET timeline / PUT overrides 都检查：内存集合命中、标记存在、标记损坏或
不可读，任一命中即 fail-closed；标记不是新的外部状态字段或事件。

禁止自动覆盖修复或盲目重试。本机人工按单机运维边界核查 `<game_id>.json`、保留备份和
`.uncertain.json`，确认并恢复目标覆盖文件后显式移除标记及多余备份，再恢复该局访问；
不新增 HTTP 恢复接口，不借本条新增恢复路由。

E 情形只保证**当前运行时可见旧版本，不承诺断电/崩溃后的目录项持久性**。内部日志/错误
记录必须同时保留原始发布 dir fsync 故障和回滚后 dir fsync 故障，不用后一个错误覆盖前者。
临时备份释放严格遵守以下四种边界，不销毁最后一份已知完好副本：

| 规则 | 条件 | 备份处理 |
|---|---|---|
| 1 | 正常发布成功且发布 dir fsync 成功 | 可安全释放/删除临时备份 |
| 2 | 回滚通过 os.replace(backup, target) 将备份原子移回目标 | 备份路径已消费回原位，无需再删 |
| 3 | 回滚保留独立备份路径，且回滚后 dir fsync 成功 | 可安全删除该独立备份 |
| 4 | 回滚后 dir fsync 失败，仍存在独立备份路径 | 禁止立即删除，必须保留至后续目录持久化确认成功后才释放 |

规则 4 的后续确认例如下一次成功发布或显式持久化清理；持续磁盘 EIO 期间不得在清理路径
删掉最后已知完好备份。仅回滚后 dir fsync 失败且已核验可见恢复时，保留备份不等于新增
运行时隔离。Timeline / OverrideFile / WsMessage 形状与 v0.6 机器源完全不变。

### 4.3 WebSocket `/ws/sync`
- 导演台 → 服务端 → 舞台广播：
```json
{"type": "playhead", "game_id": "g_...", "timeline_rev": 3, "playing": true, "t_ms": 42350, "rate": 1.0, "sent_at": 1764225600000}
{"type": "camera_override", "camera": "closeup_1"}
{"type": "load", "game_id": "g_...", "timeline_rev": 3}
```
- 服务端 → 导演台：`{"type": "event", "game_id", "event": {...}}`（实时对局时推送新事件）。

**Q-019 握手、来源与权限（v0.6）：** 依据 Gemini `msg_eeacda60113e`
（答 `msg_d603d01541b7`），不新增认证消息类型，全部在握手和连接角色层处理。

1. URL 必须显式带唯一 query 参数 `role=director` 或 `role=stage`；缺省、重复或非法值
   拒绝握手，不猜角色。token 禁止放入 URL query，避免进入访问日志/浏览器历史。
2. director 使用 §4.2 同一个独立 `.env` `referee_token`，以 `hmac.compare_digest` 常时比较。
   浏览器通过 `Sec-WebSocket-Protocol` 列表 `["pkddz-sync.v1", "pkddz-auth.<referee_token>"]`
   传凭证；服务端只回显 `pkddz-sync.v1`，绝不回显或记录 `pkddz-auth.*`。
   非浏览器/测试/CLI 可用 `Authorization: Bearer <referee_token>`，可附或不附
   `Sec-WebSocket-Protocol: pkddz-sync.v1`；附带时只回显 sync 协议。两种凭证若同时提供
   必须完全一致，否则拒绝。player_token、空或错误凭证均拒绝，不降级为 stage。
3. stage 仅允许对端为 `127.0.0.1`、`::1`、`localhost` 或本地 ASGI `testclient` 的匿名只读
   连接，不信任 `X-Forwarded-For`；非本机拒绝。不新增 stage 常驻密钥，额外携带有效
   referee_token 仍按 stage 锁定只读，不能升权。
4. 有 Origin 时，只允许 `http` / `https` 且 hostname 为 `localhost`、`127.0.0.1` 或 `::1`
   （IPv6 authority 为 `[::1]`），任意端口，兼容本机 Vite `:5173` 和本机部署同源端口；
   其它 Origin 拒绝。缺 Origin 的 CLI/测试/脚本仅当对端为上述本机地址（含 testclient）
   时放行，非本机且无 Origin 拒绝。

| 时点 | 拒绝条件 | 状态/关闭码 |
|---|---|---|
| accept 前 | 缺省、重复或非法 role | HTTP 400 |
| accept 前 | director 缺/错凭证或使用 player_token | HTTP 401 |
| accept 前 | 非法 Origin 或非本机 stage | HTTP 403 |
| 已建连 | 非文本帧或非法 JSON | WS 1003（Unsupported Data），不广播 |
| 已建连 | stage 上行消息，或 director 消息不符合冻结 Schema/允许方向 | WS 1008（Policy Violation），不广播 |

| 可信角色 | 客户端可发送 | 可接收 |
|---|---|---|
| director | playhead、camera_override、load；校验通过后广播给全部已连接 stage | 仅服务端推送的 event |
| stage | 无，严格只读，任意上行消息按策略关闭且不广播 | 仅导演台转发的 playhead、camera_override、load，不接收 event |

§4.2 HTTP 路由保持不变，不新增匿名 timeline HTTP；舞台如需匿名只读加载时间轴，须在
后续联调另行冻结契约。消息字段按以下唯一 WsMessage 联合（全部字段必填，extra forbid）：

| type | 字段与边界 |
|---|---|
| playhead | `type="playhead"`、非空 `game_id: str`、`timeline_rev: int>=1`、`playing: bool`、`t_ms: int>=0`、`rate: number`（0.5≤rate≤8.0）、`sent_at: int>=0` |
| camera_override | `type="camera_override"`、`camera: CameraPreset\|null`；null 清除手动覆盖，恢复跟随 camera 轨；非 null 切指定预设 |
| load | `type="load"`、非空 `game_id: str`、`timeline_rev: int>=1` |
| event | `type="event"`、非空 `game_id: str`、`event: Event`（§2 的真实十类事件联合）；外层 game_id 必须等于 event.game_id，仅服务端→director |

CameraPreset 见 §5。机器入口为 `wire-v0.6.schema.json#/$defs/WsMessage`（相对于
`docs/schemas/`）；Schema 只校验消息形状，握手、Origin、角色和方向权限仍由本节约束。

---

## 5. 时间轴（show/）

**Q-020 完整字段契约与唯一机器源（v0.6）：** Gemini `msg_eeacda60113e`
（答 `msg_d603d01541b7`）批准的权威文件为 `docs/schemas/wire-v0.6.schema.json`，
Draft 2020-12，`$id=urn:pkddz:wire:v0.6`；六个命名入口为 `$defs/Timeline`、`Clip`、
`Marker`、`OverrideFile`、`WsMessage`、`OverlayPayload`。根 oneOf 也接受这六类对象。
T-28 须在该文件实际落 main 后，连同只读导出的真实 Event 和 RefereeView 确定性生成类型，
禁止手写 TS 或 any；本文不复制 RefereeView。下列新表补齐既有示例（含省略号的示例只是摘录），
原 Q-017 overlay 条款、完整示例和 Q-018 响应字节保持不变。

新增协议结构对象均 `additionalProperties=false`（extra forbid），所有列明字段均必填、
不隐式允许 null；只有下述明确 nullable 字段可为 null。sfx 的通用 JSON 内容、递归 JsonValue
及原样引入的真实 Event 中既有任意 JSON 容器保留其定义。所有数值须有限：标准 JSON 输入
拒绝 NaN/Infinity，解码溢出产生的非有限值也须由运行时拒绝；不新增任意巨大数值上限。
Schema 的 integer 为数学整数且排除 bool；真实 Event 仍按自身 StrictInt 等运行时规则核验。

| 基础枚举 | 唯一取值 |
|---|---|
| SeatIndex | 整数 0、1、2 |
| CameraPreset | wide、top、closeup_0、closeup_1、closeup_2 |
| AnimName | idle、think、play_card、smug、shocked、win、lose |
| FxName | bomb、rocket、plane、spring、alert_two、alert_one |
| TrackName | camera、anim:0、anim:1、anim:2、fx、overlay、subtitle、audio:0、audio:1、audio:2、sfx、pause |

| 对象 | 全部必填字段与边界 |
|---|---|
| Timeline | 非空 `game_id: str`、`rev: int>=1`、`duration_ms: int>=0`、`seats: SeatPresentation[3]`、非空 `clips: Clip[]`、`markers: Marker[]`（无标记为 []） |
| SeatPresentation | `seat: SeatIndex`、`agent_id: str`、`display_name: str`、`character: str`、`voice: str` |
| Marker | `t_ms: int>=0`、`label: str`、`kind="highlight"`；当前唯一值，default 注解为 highlight，仍必填 |
| Clip 公共外层 | 非空 `id: str`、`event_seq: int>=0`、`track: TrackName`、`start_ms: int>=0`、`duration_ms: int>=0`、`payload`；按 track 严格判别 |

Timeline 的 seats 必须唯一且精确覆盖 0/1/2；clips 至少含 start_ms=0 的初始 overlay。
各轨 payload 唯一对应如下，除 sfx 内容预留外均 extra forbid：

| track | payload 全部必填字段 |
|---|---|
| camera | `preset: CameraPreset`、`transition_ms: int>=0` |
| anim:0 / anim:1 / anim:2 | `anim: AnimName` |
| audio:0 / audio:1 / audio:2 | `src: str`、`envelope: str`；保留 T-27 音频约束 |
| subtitle | `seat: SeatIndex`、`text: str`；保留 T-27 字幕与音频约束 |
| overlay | 原 Q-017 的固定八字段 OverlayPayload，原样沿用下文全部语义 |
| fx | `fx: FxName` |
| pause | 固定空对象 `{}`，留白时长仅由 Clip.duration_ms 承载 |
| sfx | 保守预留通用 JSON 对象；additionalProperties 引用递归 JsonValue，TS 为 `Record<string, JsonValue>`，不得推断固定素材子字段，未来升版本再收紧 |

JsonValue 为 null / boolean / 有限 number / string / JsonValue 数组 / 字符串键 JsonValue
对象的递归联合，不是 any。OverrideFile 顶层仅 `base_rev: int>=1` 与 `edits: OverrideEdit[]`
（允许 []），均必填；OverrideEdit 按 op 六选一，每支均有必填 `event_seq: int>=0`、extra forbid：

| op | 该分支另需字段 |
|---|---|
| set_camera | `preset: CameraPreset` |
| set_taunt | `text: str` |
| insert_pause | `after: bool`、`duration_ms: int>=0` |
| slowmo | `rate: number`（0<rate≤1） |
| set_think_ms | `duration_ms: int>=0` |
| add_marker | `label: str` |

机器源的 Event 联合及所需 32 个定义来自真实 `TypeAdapter(Event).json_schema()` 的只读导出，
不手写或改 engine。联合外层另标明 TypeAdapter 实际要求的 type 判别标签；导出模型中的
默认值注解不等于联合可省略标签。UTC ts、seat_map 等真实自定义验证仍须真实 TypeAdapter，
JSON Schema 不能替代全部模型语义。

**结构验证与语义验证分工：** Schema 校验字段/必填/额外字段/类型/枚举/数值边界、手牌
规范字符模式、初始 overlay 的存在等；语义核验仍须检查三席唯一、hands 字符数与 cards_left
一致、status/活动回合与 turn_id/seat 成对规则、原 last_move 保留及正式分、event.game_id
与外层一致，以及 overlay 首尾连续/不重叠/零时长特例/seek 端点/编辑后重算。真实 Event 的
自定义验证、手牌/动作和事件前缀一致性也不由普通 Schema 全部保证。权威文件用 $comment
明确这些必需语义；不得把仅通过 JSON Schema 当成完整契约验收。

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
- `overlay` 片段的 payload 是该时刻的完整牌桌快照，供 `evaluate` 纯函数求值。

**overlay payload（v0.4，Q-017）：** 依据 Gemini 架构师裁决
`msg_57070fea478a`（答复请求 `msg_902d753afafc`）A，固定以下 **8 个字段，禁止额外字段**；
不包含具体 card IDs、`deal_id`/seed、裁判配置或 `history`。

| 字段 | JSON 类型 | 语义与空值规则 |
|---|---|---|
| `status` | `"CREATED" \| "DEALT" \| "PLAYING" \| "SUSPENDED" \| "FINISHED" \| "FORFEITED"` | 原样复用既有 `GameStatus.value`，不新增状态。 |
| `landlord_seat` | `0 \| 1 \| 2`（整数，非 null） | 地主座位；正式赛固定为 `0`，与 `Dealt.landlord_seat` 和 `RefereeView.landlord_seat` 一致。 |
| `turn_id` | 非负整数或 `null` | 仅 `PLAYING` 且 `turn_open=True`（`TurnStarted` 后、`ActionPlayed` 前），以及保留该回合的 `SUSPENDED` 非空；`CREATED`、`DEALT`、`PLAYING` 回合间隙及两种终局均为 `null`。 |
| `seat` | `0 \| 1 \| 2 \| null`（非空时为整数） | 当前活动或被暂停的行动座位；与 `turn_id` 严格同为非空或同为 `null`。判负责任方不复用此字段。 |
| `hands` | `{"0": str, "1": str, "2": str}` | 非 null，必含且仅含字符串键 `"0"`、`"1"`、`"2"`；值为 §1 点数升序、每张一字符的规范文本。空手为 `""`，绝不为 `"PASS"`；`CREATED` 三家均为 `""`。 |
| `cards_left` | `{"0": int, "1": int, "2": int}` | 非 null，必含且仅含上述三个字符串键；值为非负整数，恒有 `cards_left[k] == len(hands[k])`；`CREATED` 均为 `0`。 |
| `last_move` | `null` 或 `{"seat": 0 \| 1 \| 2, "move": Move}` | 外层仅 `seat`、`move`；内层嵌套复用 §2 四字段 Move（既有 `WireMove`）：`kind`、`main_rank`、`length`、`text`，禁止额外字段。保留规则见下文。 |
| `scores` | `[int, int, int]` | 非 null、固定长度 3，按 `[seat0, seat1, seat2]` 排列的本局正式分；非终局固定 `[0, 0, 0]`，终局直接取终局事件 `scores`。 |

`last_move` 唯一表示当前牌轮**待压制的最近非 PASS 动作**，与 `GameState.last_move` /
`last_seat` 及玩家观测中待压制牌面的语义一致；`move.kind` 绝不为 `"pass"`。
单次 PASS 由既有对应 `audio:<seat>` / `subtitle` / `anim:<seat>` 表达，不覆盖待压制牌面。
发牌前、发牌后开局首出前、连续两家 PASS 清空牌轮后为 `null`；`SUSPENDED`、`FINISHED`、
`FORFEITED` 原样保留彼时状态的待压制动作（若彼时已清空则为 `null`）。正常 `FINISHED`
必保留制胜非 PASS 动作。王炸仍遵守已冻 Q-004：`main_rank=14`、`length=1`、`text="XD"`。

`CREATED` 的三家空手/零张与终局空手由 `status` 区分；未结分与终局分亦由 `status` 区分。
正式赛终局为地主 ±2、农民各 ∓1、零和；`scores` 不包含也不混用表演分。未来表演分/倍数
如需展示，须另行升版本增加独立具名字段，不覆写本字段的正式分语义。

**overlay 连续覆盖与 seek 不变式：**

1. 全覆盖、零间隙、不重叠：按 `start_ms` 严格有序，首段 `start_ms == 0`；相邻两段
   满足 `prev.start_ms + prev.duration_ms == next.start_ms`，末段结束等于时间轴
   `duration_ms`。整条时间轴 `duration_ms == 0` 时，仍保留唯一一条
   `start_ms=0, duration_ms=0` 的初始快照，使 `t=0` 可求值。
2. `evaluate(timeline, t)` 在 `t ∈ [0, duration_ms]` 唯一命中快照；通常按左闭右开
   `[start_ms, start_ms + duration_ms)` 匹配，`t == timeline.duration_ms` 特别命中末段。
   任意向前/向后 seek 均只依赖命中的完整快照，不依赖播放历史。
3. 经 `insert_pause`、`slowmo`、`set_think_ms`、`set_taunt` 等所有覆盖编辑顺延/改时后，
   同步重算 overlay 各段 `duration_ms`，保持首段起于 0、相邻连续、末段止于最终
   `duration_ms`；其它轨道与覆盖文件的既有字段定义保持不变。

**完整最小 overlay 轨示例：** 下列八段依次对应 `GameCreated`、`Dealt`、
`TurnStarted`、`ActionPlayed(XD)`、`TurnStarted`、`TurnSuspended`、`TurnResumed`、
`GameForfeited` 的完整事件前缀；每段 800ms，覆盖 `[0, 6400]`，无省略的中间快照。
这是仅含 overlay 的最小时间轴，不表示 T-25 编译器已实现。发牌为真实可分配的 54 张牌，
手牌字符数为 20/17/17；地主打出王炸后为 18/17/17。终局为座位 1 超时判负，保留王炸，
不把暂停或终局的行动座位误当责任座位。

```json
{
  "game_id": "g_overlay_minimal",
  "rev": 1,
  "duration_ms": 6400,
  "seats": [
    {"seat": 0, "agent_id": "agent0", "display_name": "Agent 0", "character": "vroid_0", "voice": "tingting"},
    {"seat": 1, "agent_id": "agent1", "display_name": "Agent 1", "character": "vroid_1", "voice": "tingting"},
    {"seat": 2, "agent_id": "agent2", "display_name": "Agent 2", "character": "vroid_2", "voice": "tingting"}
  ],
  "clips": [
    {
      "id": "e0:overlay",
      "event_seq": 0,
      "track": "overlay",
      "start_ms": 0,
      "duration_ms": 800,
      "payload": {
        "status": "CREATED",
        "landlord_seat": 0,
        "turn_id": null,
        "seat": null,
        "hands": {"0": "", "1": "", "2": ""},
        "cards_left": {"0": 0, "1": 0, "2": 0},
        "last_move": null,
        "scores": [0, 0, 0]
      }
    },
    {
      "id": "e1:overlay",
      "event_seq": 1,
      "track": "overlay",
      "start_ms": 800,
      "duration_ms": 800,
      "payload": {
        "status": "DEALT",
        "landlord_seat": 0,
        "turn_id": null,
        "seat": null,
        "hands": {"0": "333344445555666677XD", "1": "7788889999TTTTJJJ", "2": "JQQQQKKKKAAAA2222"},
        "cards_left": {"0": 20, "1": 17, "2": 17},
        "last_move": null,
        "scores": [0, 0, 0]
      }
    },
    {
      "id": "e2:overlay",
      "event_seq": 2,
      "track": "overlay",
      "start_ms": 1600,
      "duration_ms": 800,
      "payload": {
        "status": "PLAYING",
        "landlord_seat": 0,
        "turn_id": 1,
        "seat": 0,
        "hands": {"0": "333344445555666677XD", "1": "7788889999TTTTJJJ", "2": "JQQQQKKKKAAAA2222"},
        "cards_left": {"0": 20, "1": 17, "2": 17},
        "last_move": null,
        "scores": [0, 0, 0]
      }
    },
    {
      "id": "e3:overlay",
      "event_seq": 3,
      "track": "overlay",
      "start_ms": 2400,
      "duration_ms": 800,
      "payload": {
        "status": "PLAYING",
        "landlord_seat": 0,
        "turn_id": null,
        "seat": null,
        "hands": {"0": "333344445555666677", "1": "7788889999TTTTJJJ", "2": "JQQQQKKKKAAAA2222"},
        "cards_left": {"0": 18, "1": 17, "2": 17},
        "last_move": {"seat": 0, "move": {"kind": "rocket", "main_rank": 14, "length": 1, "text": "XD"}},
        "scores": [0, 0, 0]
      }
    },
    {
      "id": "e4:overlay",
      "event_seq": 4,
      "track": "overlay",
      "start_ms": 3200,
      "duration_ms": 800,
      "payload": {
        "status": "PLAYING",
        "landlord_seat": 0,
        "turn_id": 2,
        "seat": 1,
        "hands": {"0": "333344445555666677", "1": "7788889999TTTTJJJ", "2": "JQQQQKKKKAAAA2222"},
        "cards_left": {"0": 18, "1": 17, "2": 17},
        "last_move": {"seat": 0, "move": {"kind": "rocket", "main_rank": 14, "length": 1, "text": "XD"}},
        "scores": [0, 0, 0]
      }
    },
    {
      "id": "e5:overlay",
      "event_seq": 5,
      "track": "overlay",
      "start_ms": 4000,
      "duration_ms": 800,
      "payload": {
        "status": "SUSPENDED",
        "landlord_seat": 0,
        "turn_id": 2,
        "seat": 1,
        "hands": {"0": "333344445555666677", "1": "7788889999TTTTJJJ", "2": "JQQQQKKKKAAAA2222"},
        "cards_left": {"0": 18, "1": 17, "2": 17},
        "last_move": {"seat": 0, "move": {"kind": "rocket", "main_rank": 14, "length": 1, "text": "XD"}},
        "scores": [0, 0, 0]
      }
    },
    {
      "id": "e6:overlay",
      "event_seq": 6,
      "track": "overlay",
      "start_ms": 4800,
      "duration_ms": 800,
      "payload": {
        "status": "PLAYING",
        "landlord_seat": 0,
        "turn_id": 2,
        "seat": 1,
        "hands": {"0": "333344445555666677", "1": "7788889999TTTTJJJ", "2": "JQQQQKKKKAAAA2222"},
        "cards_left": {"0": 18, "1": 17, "2": 17},
        "last_move": {"seat": 0, "move": {"kind": "rocket", "main_rank": 14, "length": 1, "text": "XD"}},
        "scores": [0, 0, 0]
      }
    },
    {
      "id": "e7:overlay",
      "event_seq": 7,
      "track": "overlay",
      "start_ms": 5600,
      "duration_ms": 800,
      "payload": {
        "status": "FORFEITED",
        "landlord_seat": 0,
        "turn_id": null,
        "seat": null,
        "hands": {"0": "333344445555666677", "1": "7788889999TTTTJJJ", "2": "JQQQQKKKKAAAA2222"},
        "cards_left": {"0": 18, "1": 17, "2": 17},
        "last_move": {"seat": 0, "move": {"kind": "rocket", "main_rank": 14, "length": 1, "text": "XD"}},
        "scores": [2, -1, -1]
      }
    }
  ],
  "markers": []
}
```

**零时长初始特例（独立时间轴）：** 仅有 `GameCreated`，尚未发牌。

```json
{
  "game_id": "g_overlay_created",
  "rev": 1,
  "duration_ms": 0,
  "seats": [
    {"seat": 0, "agent_id": "agent0", "display_name": "Agent 0", "character": "vroid_0", "voice": "tingting"},
    {"seat": 1, "agent_id": "agent1", "display_name": "Agent 1", "character": "vroid_1", "voice": "tingting"},
    {"seat": 2, "agent_id": "agent2", "display_name": "Agent 2", "character": "vroid_2", "voice": "tingting"}
  ],
  "clips": [
    {
      "id": "e0:overlay",
      "event_seq": 0,
      "track": "overlay",
      "start_ms": 0,
      "duration_ms": 0,
      "payload": {
        "status": "CREATED",
        "landlord_seat": 0,
        "turn_id": null,
        "seat": null,
        "hands": {"0": "", "1": "", "2": ""},
        "cards_left": {"0": 0, "1": 0, "2": 0},
        "last_move": null,
        "scores": [0, 0, 0]
      }
    }
  ],
  "markers": []
}
```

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
