# 待裁决问题

> 编码 agent 发现需求/契约矛盾或需新增依赖时在此追加，并停止该任务等待架构师裁决。
> 格式：`## Q-序号 [任务编号] 标题`，写明 背景 / 选项 / 建议；架构师在下方写 **裁决：**。

## Q-001 [需求 §6] 待用户拍板事项
见 `02-requirements.md` §6：规则细节、正式赛牌组数、推理档位、角色形象、TTS 提供方。
**裁决：** 待定（P0 按默认值推进，不阻塞）。

## Q-002 [T-01] “忽略逗号”的字符集合是否包括中文标点

**状态：** 已由主人裁决采用 B，本次同步到 `05-interfaces.md` §1 v0.2 并实施；以下背景及对比保留为 v0.1 历史记录。

**背景与精确位置（v0.1）：** `docs/05-interfaces.md` §1 第 17 行原文为“**parse 容错**：忽略空格、逗号；小写转大写；`10`→`T`；`小王`/`BJ`/`x`→`X`；`大王`/`RJ`/`d`→`D`；`过`/`不出`/`pass`→`PASS`”。其中“逗号”没有列明是仅 ASCII 逗号 `,`（U+002C），还是也包括全角逗号 `，`（U+FF0C），以及是否接受常用于枚举牌面的顿号 `、`（U+3001）。架构 §4 同样未明确这个字符集合，当时不能将现有实现或审核建议视为主人的裁决。

**裁决前行为与复现（v0.1）：** 当时 `src/pkddz/core/cards.py:129` 仅删除 ASCII 逗号，实际执行 `to_text(parse(text))` 的历史结果如下。

| 输入 | 实际结果 |
|---|---|
| `3,4` | `34` |
| `3，4` | `ParseError: 无法解析牌面字符：，` |
| `3、4` | `ParseError: 无法解析牌面字符：、` |

修订前 `tests/core/test_cards.py:163` 的 `unsupported-fullwidth-comma` 用例要求 `3，4` 抛出 `ParseError`；本轮按已批准 B 改为成功期望，并补充分隔符回归测试。

**实际影响：** 中文输入法用户输入 `3，4` 或 `3、4` 时，即使意图与 `3,4` 相同，也会解析失败。选择扩展字符集合会改变解析结果和现有全角逗号测试的期望；选择维持现状则需要明确告知调用方只能使用 ASCII 逗号。

**选项：**

- A：明确仅忽略 ASCII 逗号 `,`，继续拒绝 `，` 和 `、`；维持当前行为与现有测试，中文标点仍会导致解析失败。
- B：明确同时接受 `,`、`，`、`、` 作为分隔符；改善中文输入容错，裁决后需相应调整实现与测试，但不自动接受其他标点。分隔符能否出现在别名内部另由 Q-003 裁决。

**建议：** 推荐 B，接受两种常见中文标点，与架构审核建议一致；批准情况见下方裁决。

**裁决：** 2026-11-27，主人原话：“按照架构师的说法来做”。协调者在本轮派工 `task_f869fa91ea73` / `ctx_74a7fe238338` 明确确认 Q-002/Q-003 均采用 B，并授权仅同步修改 `05-interfaces.md` §1 解析约定及必要版本标记为 v0.2。接受 `,`、`，`、`、` 三种分隔符及既有空白；其出现位置遵循 Q-003 B，未授权扩展其他标点或其他接口。

**落实：** 按分隔符分段解析；三种标点及空白可混用、重复、置于首尾，`3，4`、`3、4` 和完整别名间混用分隔符均可解析；物理牌数及未知字符校验保留。

## Q-003 [T-01] 分隔符是否可以插入牌面别名内部

**状态：** 已由主人裁决采用 B，本次同步到 `05-interfaces.md` §1 v0.2 并实施；以下背景及对比保留为 v0.1 历史记录。

**背景与精确位置（v0.1）：** `docs/05-interfaces.md` §1 第 17 行写“忽略空格、逗号”，同时列举 `10`、`BJ`、`RJ`、`小王`、`大王`、`pass` 等别名，但未明确分隔符可否插在别名内部，也未明确必须先识别完整别名再处理分隔符。Q-001 未覆盖此边界；Q-002 仅讨论接受哪些标点，不能代替本问题。

**裁决前行为与复现（v0.1）：** 当时 `_normalize`（`src/pkddz/core/cards.py:128` 起）先删除所有空白和 ASCII 逗号、转大写，再替换牌面别名；`parse` 随后判断 PASS。实际执行 `to_text(parse(text))` 的历史结果如下：

| 输入 | 实际结果 | 原因 |
|---|---|---|
| `1 0` | `T` | 先拼成 `10`，再识别十 |
| `B,J` | `X` | 先拼成 `BJ`，再识别小王 |
| `P A S S` | `PASS` | 先拼成 `PASS`，再识别不出 |
| `10 J` | `TJ` | 完整别名与牌面之间的空格也被删除 |
| `BJ,RJ` | `XD` | 两个完整别名之间的逗号被删除 |
| `3 PASS` | `ParseError: 无法解析牌面字符：P` | PASS 与牌面混合仍然失败 |

**实际影响：** 字符级删除能容忍被空格或逗号拆开的别名，也会把本来不完整的片段静默拼成合法动作，尤其 `P A S S` 会变成不出。若改为完整 token 边界，当前已接受的前三种输入将被拒绝，属于收紧容错范围；未来若按 Q-002 扩展分隔符，也必须明确是否允许它们参与这种拼接。

**选项：**

- A：明确采用当前字符级删除规则，允许分隔符出现在别名内部；保留 `1 0`→`T`、`B,J`→`X`、`P A S S`→`PASS`。兼容当前输入，但需要接受跨片段拼接和静默归一化的影响。
- B：只允许完整牌面或别名 token 之间出现分隔符，不允许分隔符拆开同一个 token；裁决采用此方案后，前三种输入应拒绝，`10 J`、`BJ,RJ` 等完整 token 间分隔仍可接受，连续牌串仍可按完整 token 识别，PASS 仍须独占整个动作。此方案需要词法边界处理并调整测试，会改变当前容错行为。

**建议：** 倾向 B，让完整别名的边界可预测，避免不完整片段静默成为另一动作；兼容性变化及批准情况见下方裁决。

**裁决：** 2026-11-27，主人原话：“按照架构师的说法来做”。同本轮派工 `task_f869fa91ea73` / `ctx_74a7fe238338` 确认采用 B，并授权同步 `05-interfaces.md` §1 到 v0.2：分隔符仅能出现在完整牌面或别名 token 之间，禁止先删分隔符再拼接不完整别名；`1 0`、`B,J`、`P A S S`、`小 王` 等拆开的别名必须抛 `ParseError`。

**落实：** 每段先识别完整别名并校验，再组合牌面；大小写、既有完整别名及相邻无分隔的 `10BJRJ`、`小王大王` 等能力保留，PASS 独占整个动作、禁止混牌或重复的校验不变。公开签名、依赖及 Q-004/Q-005 已确认实现均不变。

## Q-004 [T-02] 连续牌型主点数及多解飞机的规范结果

**状态：** 已由主人裁决采用建议 A；经协调者明确指令恢复实现。

**背景：** `05-interfaces.md` §2 规定 `Move.main_rank` 和 `length`，
但未定义顺子、连对和飞机的主点数取连续段的最小还是最大点数，
也未定义 PASS、王炸的主点数。`04-implementation-plan.md` T-02 的
`classify(vec, cfg) -> Move | None` 只能返回一种解释，多解时尚无优先级。

**具体影响：** `34567` 可取主点数 3 或 7；`333444555666` 可解释为
四组三张的裸飞机，也可能解释为三组飞机带同点的三张单翅膀（取决于 Q-005）。
若允许重复单翅膀，`3334445556667778` 还可取 `333444555666` 或
`444555666777` 作四组主牌，导致相同输入返回不同 `main_rank`。

**选项：**

- A：连续牌型取最大主牌点数；PASS 用 `main_rank=-1`，王炸用大王索引 14，
  两者 `length=1`；多解时先取裸飞机，再取飞机带单、飞机带对，
  同一牌型优先较长主牌段，再优先最大 `main_rank`。
- B：连续牌型取最小主牌点数；PASS、王炸取值及多解优先级由主人另行明确。

**建议：** 采用 A，保证单个计数向量返回确定结果；批准情况见下方裁决。

**裁决：** 2026-11-27，主人原话：“直接按照004来吧”。
协调者通过消息 `msg_201d47a4ddce` 明确按本问题已呈交的建议 A 执行：
连续主牌段取最大点数索引；PASS 的 `main_rank=-1`、王炸为 14，
两者 `length=1`；多解优先裸飞机、飞机带单、飞机带对，
同型优先较长主牌段，再取最大的 `main_rank`。
本次仅裁决 Q-004，不自动批准 Q-002、Q-003、Q-005；
`05-interfaces.md` 不改动。

## Q-005 [T-02] 单翅膀重复点数及四带二对的拆分边界

**状态：** 已由主人明确采纳架构师方案 A，进入实现。

**背景：** `02-requirements.md` FR-RULE-01 列出飞机带单、飞机带对、
四带二单、四带二对；FR-RULE-03 默认禁止飞机翅膀包含炸弹四张，
但未明确多张单翅膀是否必须点数互异，以及四带二对的两对是否必须异点。
`05-interfaces.md` §6.3 已冻结四个规则开关，本问题不请求增加开关。

**具体影响：** `33344455` 的两张单翅膀同点；`3334445556667778`
包含三张同点单翅膀；`333344` 的四带二单实际带一对；`33334444`
可将四张 4 拆成两对，是否属于四带二对会改变识别结果。
若 `plane_wings_allow_bomb_cards=true`，还需明确飞机带对能否把四张同点牌
拆为两对；`allow_rocket_as_pair_kicker=true` 是否适用于所有需要对子带牌的牌型。

**选项：**

- A：单翅膀按张数计，可同点（默认仍受主牌冲突及飞机炸弹翅膀开关约束）；
  四带二单允许带一对；对子带牌要求每对各自同点且不同对之间异点，
  四张同点牌不能拆成两对；王炸作对子开关对三带二、飞机带对、四带二对均生效。
- B：单翅膀也必须异点，或允许四张拆两对，或王炸开关仅适用于部分牌型；
  请主人明确上述各例及开关开启后的期望结果。

**建议：** 倾向 A；默认保留重复单翅膀，同时明确对子带牌的组数边界，
不把“飞机翅膀可含炸弹四张”自动解释成“可拆成两对”。批准情况见下方。

**裁决：** 2026-11-27，主人原话：“按照架构师的说法来做”。
协调者通过消息 `msg_98c321c0f2a7` 明确确认采纳架构师的本问题 A：
单翅膀可同点（`33344455` 合法）；四带二单可带一对（`333344` 合法）；
多组对子带牌之间必须异点，四张同点牌不能拆成两对（`33334444` 非法），
即使打开 `plane_wings_allow_bomb_cards` 也不能拆四张作两对；
`allow_rocket_as_pair_kicker` 对三带二、飞机带对、四带二对均生效。
其余开关保持原契约及 Q-004 A；`05-interfaces.md` 不改动。
同次消息告知 Q-002/Q-003 B 也已获主人确认，由协调者另行安排 T-01 修订；
本 T-02 保持牌面解析及其测试原样，原问题的历史记录完整保留。

## Q-006 [T-05] 计分内部接口与正式分边界

**状态：** 已裁决；由协调者授权本轮文档 worker 集中登记，T-05 可按裁决继续。

**架构师裁决：2026-11-28。** 以下来自协调者转交的架构师裁决（`msg_19f2d9c825a9`），
集中登记授权为 `msg_14c7e2ffa4ee`；仅冻结内部约定，不修改 05。

05 冻结 `GameFinished` 的 `winner_side`（`landlord` / `farmers`）、按座位的
`scores[3]`、`bombs`、`rockets`、`spring`、`anti_spring`，以及正式赛地主 ±2、
农民各 ±1 且不计倍数。`GameFinished.scores` 和 `GameForfeited.scores` 只放正式分
（FR-STAT-01），表演赛分由统计或 T-36 现算。

`core/scoring.py` 的内部纯函数统一约定：

```python
class Side(StrEnum):
    LANDLORD = "landlord"
    FARMERS = "farmers"


def official_scores(winner_side: Side, landlord_seat: int) -> tuple[int, int, int]


@dataclass(frozen=True)
class ShowFactors:
    bombs: int
    rockets: int
    spring: bool
    anti_spring: bool


def show_multiplier(factors: ShowFactors) -> int
def show_scores(
    winner_side: Side, landlord_seat: int, base: int, factors: ShowFactors
) -> tuple[int, int, int]
```

- `show_multiplier = 2 ** (bombs + rockets + spring + anti_spring)`。
- 表演赛农民每人 ±`base × multiplier`、地主 ∓`2 × base × multiplier`，
  三家和为 0；`base` 只允许 1/2/3。
- 输入校验抛 `ValueError`：`landlord_seat` 不在 0～2；`bombs` 或 `rockets` 为负；
  `spring` 与 `anti_spring` 同时真；`spring` 真但地主未赢；
  `anti_spring` 真但农民未赢。
- T-05 只接收已判定布尔值，不判断触发条件。引擎参考：春天 = 地主胜且两名农民
  一张牌都没出；反春 = 农民胜且地主只出过首轮那一手。
- 判负局 `fault_agent` 所在阵营判负，正式分照 `official_scores` 算；05 不改。

## Q-007 [T-07] 事件序列化与状态折叠内部约定

**状态：** 已裁决；由协调者授权本轮文档 worker 集中登记，T-07 可按裁决继续。

**架构师裁决：2026-11-28。** 来源及集中登记授权同 Q-006；不修改 05。

05 只冻结跨边界字段。03 §5.1 旧表与 05 §2 冲突时以 05 为准，例如 `card_ids`、
`ok`、`GameFinished` 的 `rockets` / `anti_spring`。事件字段名、类型、可空性逐字照
05 §2：公共 `game_id`、从 0 起单调递增的 `seq`、`type`、ISO-8601 UTC 的 `ts`、
`game_clock_ms`，全部 10 种 payload、wire Move 和 Budget。`type` 用事件类名字符串。
03 指定 pydantic；若 pyproject 未有 pydantic，先登记 QUESTIONS，再按协调者批准处理
依赖，不自行改依赖。

- wire Move = `{kind, main_rank, length, text}`，`core.Move` 内部保持 `cards: CountVec`。
  序列化 `text = to_text(cards)`，反序列化 `parse(text)`；`kind/main_rank/length` 须与
  按本局 `RulesConfig` 调用 `classify` 的结果一致，否则拒绝。`main_rank` 遵守 Q-004，
  PASS = -1、王炸 = 14，不改 `core.Move`。
- 内部统一签名：`fold(events: Sequence[Event]) -> GameState`；
  `apply(state, event) -> GameState` 用于增量，`fold` 按 `apply` 归约。
  `GameState` 是 engine 内部不可变结构，字段自定，不进入 05、不对玩家暴露；
  玩家视图属 T-09。
- 状态机 FR-ENG-01：`CREATED → DEALT → PLAYING → FINISHED | FORFEITED`；
  `SUSPENDED` 由 `TurnSuspended` / `TurnResumed` 进出。非法转换、seq 断号/乱序、
  game_id 不一致抛 engine 领域异常（如 `FoldError`），不静默跳过。
- 守恒 NFR-02：`Dealt` 地主手已含底牌，20/17/17；`bottom` 仅展示，不重复计数，
  且是地主手子集。`apply` 后检查三家手牌加已出牌等于 54 张、ID 不重复；
  `Dealt` 前未分牌阶段依事件生命周期处理，不虚构牌。
  `ActionPlayed.card_ids` 必须在该座位手牌内，计数向量等于 move。
- `GameCreated.rules_config` 是 05 §6.3 四开关 dict，用 `core.RulesConfig` 校验
  `classify`。engine 可以依赖 core，反方向不行。
- 连续两家 PASS 后最后出牌者重获首出权（FR-RULE-08）；`fold` 对首出 PASS 的
  `ActionPlayed` 直接拒绝，判罚属 T-10。
- T-07 不做存储、观测、提交判罚或计分；`GameFinished.scores` 原样记录，不重算，
  T-10 在 T-05 合入后负责调用计分。

## Q-008 [T-13] 牌组集规范化格式与生成接口

**状态：** 已裁决；由协调者授权本轮文档 worker 集中登记，T-13 可按裁决继续。

**架构师裁决：2026-11-28。** 来源及集中登记授权同 Q-006；不修改 05。

FR-TOUR-01：主种子和数量生成 JSON，SHA-256 为 `dealset_id`，
路径 `data/dealsets/<sha256>.json`。文件 schema 1：

```json
{"version":1,"seed":"<str>","count":N,"deals":[{"idx":0,"hands":[[17个id],[17个id],[17个id]],"bottom":[3个id],"landlord_seat":0}]}
```

每 deal 三手各 17 张，底牌单独放；引擎写 `Dealt` 时才并入地主成为 20/17/17。
P0 不叫分，`landlord_seat` 固定为 0 表示位置 0，选手位置映射属 T-14。

- 规范字节：每个 ID 数组升序；
  `json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")`，
  无末尾换行。`dealset_id` 为这串字节的 SHA-256 小写 hex，文件就是这些字节。
- 随机用 `rng = random.Random(seed)`，seed 必须为 str 并存文本；每 deal 依次
  `rng.shuffle(list(range(54)))`，切 `[0:17]`、`[17:34]`、`[34:51]`、`[51:54]`。
  只用标准库。
- `deal_id = f"{dealset_id}:{idx}"`，供 `GameCreated.deal_id`。

`tournament/dealset.py` 的内部统一约定：

```python
@dataclass(frozen=True)
class Deal:
    idx: int
    hands: tuple[tuple[CardId, ...], ...]
    bottom: tuple[CardId, ...]
    landlord_seat: int


@dataclass(frozen=True)
class DealSet:
    seed: str
    deals: tuple[Deal, ...]


def create_dealset(seed: str, count: int) -> DealSet
def canonical_bytes(ds: DealSet) -> bytes
def dealset_id(ds: DealSet) -> str
def load_dealset(path) -> DealSet
```

`create_dealset` 要求 `count >= 1`，否则 `ValueError`；`load_dealset` 加载时复算哈希，
文件名不符报错。

CLI：`pkddz dealset create --seed <str> --count <n> [--out-dir <dir>]`，
默认 `data/dealsets`，允许新增 `--out-dir` 供测试，输出 dealset_id 和路径。
不做 T-14 轮座、T-08 存库，不决定 Q-001 的正式牌组数；05 不改。

## Q-009 [T-13] 确定性发牌单行 S311 豁免

**架构师裁决：2026-11-28，批准。** 来源：协调者转交架构师对请求msg_e8d48d06737a的裁决，
由协调者授权中央文档 worker 集中登记。

仅允许 `tournament/dealset.py` 中 `rng = random.Random(seed)` 这一行添加：

```python
# noqa: S311  确定性比赛发牌，非密码学用途（Q-008/Q-009）
```

Q-008 要求同种子可复现，`SystemRandom` 不能播种，会破坏契约；此随机数不用于令牌、
密钥或任何安全决策。不得修改全局 ruff 配置、添加 `per-file-ignores`，或用别名/动态
调用绕过规则；Q-008 算法保持。

范围仅此发牌一行。未来 token、request_id、player_token 一律用 `secrets`（05 §4.1），
任何新的 S311 仍需单独申请；不修改 05 或其他安全用途。

## Q-010 [T-06] DouZero 具名快照检查边界

**架构师裁决：2026-11-28，有条件批准。** 来源：架构师对请求消息
`msg_c9f83ba8d7d3` 的明确裁决，由协调者转交中央文档 worker 登记。

只对 `tests/oracle/vendor/douzero/` 排除 ruff format、ruff lint 和全仓 AST 扫描，
不能改官方算法以通过自有规则；以下六项限制须全部满足：

1. 精确目录，不用 `vendor/**`，不改后缀/别名绕过。`tests/oracle` 其余适配器、
   fixtures、自有测试仍全检。
2. `SOURCE.md` 写上游 URL、固定提交 `718a5c920bf3361e34178a38f3b80458e176b351`、
   5 文件原始/本地路径对照、每文件 SHA-256、Apache-2.0。`LICENSE` 原文与文件头保留。
   若确为 import 必需的最小改动，逐处记录并给改后 hash，能不改就不改。
3. 自有完整性测试读取清单、复算 hash，缺文件/改动必须失败。
4. 防吞回归：ruff `extend-exclude` 与 AST 排除对 vendor 的内容一致且正好这一具名
   路径；临时第一方违规样例放 vendor 之外的 `tests/oracle`，必须仍被检出。
5. `src` 不得 import vendor；vendor 仅供 `tests/oracle`、不进 `mypy src`/运行依赖，
   不装 torch 或 rlcard。
6. `pyproject.toml` 与 `tests/code_rules_checker.py` 的精确改动由协调者指定单一
   worker；不全局放宽，不扩大到整个 `tests/oracle`。

差分出现不可解释项仍保留测试失败并报告，不调整对拍口径；该检查豁免不是行为差异许可。

## Q-011 [T-06] 规范归类与 DouZero 应手差异的对拍口径

**状态：已由主人裁决，保留 Q-004，明确差异。** 2026-11-28，主人答复 `e153`
原话：“保留 Q-004，明确差异”；由协调者本轮派工明确转交。
原问题来源仍为协调者转交原 worker 问题 `msg_5223282145ad`，在 item11 提交选择；
此前架构师结束未答、待主人确认的历史保留，不将当时推荐冒充当时已有裁决。

**原需求位置（裁决前）：** `02-requirements.md` FR-RULE-11 要求随机 10,000 局面在默认规则下
合法动作集合一致，不一致项必须能被配置差异解释；AC-03 为 10,000 局面一致或差异可解释。
`04-implementation-plan.md` T-06 要求未解释差异失败。
本文件 Q-004 已批准单个计数向量的规范归类：先裸飞机，再飞机带单、飞机带对，
同型优先较长主牌段，再取最大主点数；此既有批准状态保持不变。

**实际反例与原失败记录：** 原 worker 已真实跑完 10,000 随机局面及 44 个边界局面，
报告唯一未解释差异是同一组牌的另一种合法牌型应手。
手牌 `666777888999` 应对 `333444555678`：DouZero 允许出这组牌，
本方按 Q-004“裸飞机优先”只允许 PASS；05 §6.3 的四个规则开关均不能解释该差异。
原 worker 的证据和失败用例保留，生产规则、上游算法、样本未改；该次真实失败不抹去，
不能因登记问题而宣称 T-06 或 AC-03 通过。Q-010 的 vendor 检查边界批准不许可行为差异。

**历史候选方案与影响（裁决前记录）：**

- A（原问题建议）：保留已批准 Q-004，在验收说明中明确允许能够严格验证的规范归类差异，
  由测试逐项解释。不能笼统忽略飞机差异或过滤样本；这会调整 FR-RULE-11 / T-06 的
  差异解释口径，须主人明确采纳并另行授权相应文档/测试变更，当前不放宽测试。
- B：严格对齐 DouZero 的合法动作集合，重新设计唯一归类、应手及相关协议，
  再重验引擎与生成器；这会涉及已批准 Q-004 及冻结接口，须先重新裁决，不能开发自行改。

**裁决落实与复审边界：** 保留已批准 Q-004 的生产规则和接口语义，采用 A 的解释方向；
仅允许经严格验证、逐项留证的 Q-004 规范归类差异，不能笼统豁免飞机差异、过滤样本，
或把未知差异判为通过。随机 10,000 局面、真实官方 oracle 和未知差异失败要求不变。
本轮最小澄清 `02-requirements.md` FR-RULE-11 / AC-03；其精确 diff 须送架构师复审，
此处不冒称该 diff 已复审通过，也不宣称 T-06 / AC-03 已完成验收。

## Q-012 [T-08] JSONL 导出行类别与原始事件 type 的字段冲突

**状态：主人及架构师已明确裁决采用两层包装。** 2026-11-28，主人答复 `e151`
原话：“采用两层包装”；架构师明确裁决来源为 `msg_5251c2f31c5d`，由协调者转交。
原问题来源仍为协调者转交原 worker 问题 `msg_2d14d0b60e92`，在 item13 提交选择；
此前架构师结束未答、待主人确认的历史保留。

**原需求位置（v0.2）：** `05-interfaces.md` §7 要求后续事件行是 `{"type":"event", ...事件}`，
而 §2 原始事件自身的 `type` 为 `GameCreated`、`ActionPlayed` 等；
`02-requirements.md` NFR-05 要求完整可独立复核的 JSONL，04 T-08 的导出验收依 05 §7。

**实际冲突示例：** 对 `type="GameCreated"` 的原始事件做同层合并时，
`{"type": "event", **raw_event}` 的结果仍是 `type="GameCreated"`，丢失导出行类别；
反向 `{**raw_event, "type": "event"}` 则丢失原始事件类型。同一层不能同时保留两个
不同值的 `type`，因此现有平铺写法不足以明确无损导出/回读格式。

**历史候选方案与影响（裁决前记录）：**

- A（原问题建议）：两层结构，外层 `type="event"`，外层 `event` 字段放完整原始事件，
  原始事件自己的 `type` 和其他字段原样保留，调用导出行不变。若主人确认，才另行授权
  仅补明 05 §7 的结构和示例，并实现相应导出/回归测试；目前不修改 §7 或采用该包装。
- B（其他候选方向）：继续平铺保留原始事件 `type`，另定不冲突的导出行类别字段；
  具体字段名及结构尚未定，须主人明确后冻结，会影响外部读取协议及兼容性，当前不实施。

**裁决落实与范围：** 采用 A，事件行固定为 `{"type":"event","event":完整 wire Event}`，
内层保留 05 §2 原始事件的自身 `type` 和所有字段，不展平；meta 与 llm_call 行不变。
05 升为 v0.3，仅修改版本号、§7 事件行那一句及新增一行示例，其余章节保持原样。
本裁决只选择外部导出包装格式。协调者已另行安排 SQLite 内部调用时间
由调用方注入 UTC 原始时间并持久化，以便重开后稳定排序；本问题不重复裁决内部存储细节，
也不宣称 T-08 已完成。本轮只同步明确裁决，不实现导出或回归测试，不采用历史候选 B。

## Q-013 [T-06 / item16] 唯一飞机主体的上游 selector 差异如何处置

**原待答登记：待 Claude 裁决，主人未选择处置方案。** 2026-11-28，主人在 item16 `e201`
及 item11 `e203` 明确“写到question里，后续claude回复”，由协调者转交；这只是指定答复者，
不表示批准建议、替代终审或上游缺陷验收例外。以下保留该时点问题和证据，后续明确答复另附。
协调者完整可读决策包请求为 `msg_985daf247082`，不以本机临时路径作为证据入口。

**原需求与未决边界：** 02 FR-RULE-11 / AC-03、04 T-06 要求真实官方 oracle 对拍并让
未知差异失败。Q-011 已允许经严格验证、逐项留证的 Q-004 规范归类差异；本例没有多解或
规范优先级变化，**不受 Q-011 自动许可**，Q-010 也仅为具名 vendor 检查边界。

**可独立读取的原始事实：** 手牌 `666777888AAA` / 上家 `333999TTTJJJ` 各 12 张，
两者点数不重叠、每点最多三张，物理上可共存。唯一合法飞机分解分别是
`666777888 + AAA` 和 `999TTTJJJ + 333`；双方长度为三组，主体最大点 8 < J，A 仅为翅膀。
项目均识别为 `plane_with_singles`，`main_rank` 为 5 / 8（本项目索引），`can_beat=false`。
官方原始 raw 为 `[[], [6,6,6,7,7,7,8,8,8,14,14,14]]`，即
`{PASS,666777888AAA}`；项目集合仅 `{PASS}`，差异的 configuration/canonical/evidence 均为空。

**机制与固定证据：** 官方 commit `718a5c920bf3361e34178a38f3b80458e176b351` 的
`douzero/env/move_selector.py`，`filter_type_11_serial_3_1` 在原文件第 61 / 65 行分别
从完整动作中所有“计数等于三”的点数取 max，第 66 行比较；因此比较 A=14 > J=11 并接受，
而合法主体本应比较 8 < J。具名快照添加五行来源头后对应第 66 / 70 / 71 行，算法未改。
T-06 分支 `guoxiang/t06-oracle` 精确阶段 tip 为
`4606c87dbf0c8a9b6d5b473497f3756f30908bf6`；该分支的
`tests/oracle/fixtures/selector-triple-wings.json` 保存 raw、唯一分解和因果，
`tests/oracle/test_selector_regression.py` 复核物理可用、唯一主体、官方独立重执行及差异仍未知。
可在该分支运行 `uv run pytest -o addopts='' -m oracle tests/oracle/test_selector_regression.py`；
该测试不靠项目动作生成器自证官方结果。快照原始/本地 hash 及来源见同分支
`tests/oracle/vendor/SOURCE.md`、`tests/oracle/vendor/manifest.json`。

**最新阶段真实结果（不是整卡验收通过）：** 同分支 `docs/reports/t06.md` 记录防伪独立部分
已修，重执行原始官方 GameEnv / detector / selector，不信任输入的 `proof.accepted` 或 raw。
原两条伪造例 2 passed，防伪/解释/完整性/边界定向 90 passed；oracle **104 passed / 1 failed**，
默认全仓 **1558 passed / 1 failed / 60 perf deselected**，唯一失败是本例。
原 10,000 随机 + 44 边界样本保留，新反例另加；没有 xfail、skip、过滤或修改生产/vendor。
T-06 / AC-03 未完成，文档分支的绿色检查不能替代该业务分支失败。

**候选处置（登记时均未获主人批准）：**

- A：严格证明上游缺陷后单列该类差异，并补充需求及验收边界；必须先获明确许可，不能
  借 Q-011 笼统吞掉 selector 错误，也不能只凭现有建议添加豁免。
- B：保持真实失败，暂不验收 T-06；继续保留原始证据，不把失败改成 xfail/skip 或过滤样本。

**请 Claude 回答：** 技术归因及候选方案应如何处理、哪些证据与需求授权尚缺；主人目前
只指定后续 Claude 答复，未选择 A/B，本登记不修改 02 的允许集合。

**此前架构师技术答复（2026-11-28，主人限定批准前）：** 架构师对请求
`msg_985daf247082` 明确认可本例为上游 selector 缺陷并推荐 A，由协调者
`msg_776899d8d4e4` 转交；但改变 02 允许集合**必须主人明确批准**。主人尚未批准 A，
批准前保持 B 的真实失败状态，T-06 / AC-03 未完成；推荐 A 不等于已授予验收例外。

**此前条件摘要（批准前历史）：候选 `UPSTREAM_DEFECT` / `UD-001`。** 绑定上述官方
`718a5c920bf3361e34178a38f3b80458e176b351`、`douzero/env/move_selector.py` 原文件
第 61 / 65～66 行及“非主体三张点数参与 max 比较”的机制，不加入当前 02 允许集合。
若主人明确批准，还须满足：独立原始官方进程确认 raw/判定；全部合法分解穷举证明无可压过
上家的主体；证明官方接受由非主体三张的 max 导致、剔除该非主体点后比较翻转。缺少任一
证明仍归未知差异。三类负例/防伪回归须齐全，原 10,000 + 44 样本保留，UD 独立列报，
vendor 与生产规则不改；本轮不实施候选规则，也不修改 02 加入该豁免，继续等待主人。

**最新状态：主人已批准 Claude 限定 A，仅具名 UD-001（2026-11-28）。** 主人在 item11
`e249` 明确“批准限定UD-001”，`e250` 恢复 In progress；架构师限定条件来源为
`msg_985daf247082`，由协调者 `msg_afbdeaa3632e` 明确转交。上文未批准/保持 B 的状态为
此前历史，当前按下列限定许可实施；批准文本**不等于 T-06 / AC-03 已验收完成**。

**获准范围与证据门槛：** `UPSTREAM_DEFECT` / `UD-001` 只绑定固定官方
`718a5c920bf3361e34178a38f3b80458e176b351` 的 `filter_type_11_serial_3_1` 机制：
具名快照 `tests/oracle/vendor/douzero/env/move_selector.py` 第 64～70 行从整个动作中
所有计数为三的点数取 max，比较接第 71 行，把非主体三张翅膀点误计为主点；该快照含五行
来源头，对应上游原文件第 59～65 行及第 66 行比较，与前述原文件行号一致。
仅当以下三项证据齐全，才可按 Q-013 严格验证、逐项留证的具名 UD-001 解释差异：

1. 独立重执行原始官方进程，确认真实 raw 集合和 selector 接受，不信任外部伪造 proof。
2. 穷举全部合法分解，证明没有能够压过上家的合法飞机主体，而非只检查项目规范分类结果。
3. 证明官方接受由非主体三张参与 max 导致，并从 max 比较候选中剔除该非主体点后比较翻转。

缺任意一项仍归未知并失败；已批准的三类负例/防伪回归须逐项覆盖：

1. 主体自身最大点确实更大的合法飞机带翅膀，必须合法接受并与官方一致。
2. 翅膀点虽大，但存在另一合法且主体更大、能够压过上家的主体分解的手牌，不得归 UD-001。
3. 伪造 proof 对 UD 同样必须经固定官方独立重执行核对并拒绝，不能进入 UD 解释统计。

统计验收口径固定：原 10,000 随机 + 44 边界，以及既有 **2 个配置差异、1 个 Q-004
规范归类差异**的统计原样保留；新增 UD 单独计数，**未知差异须为 0**。
原始动作集和新反例不删，不得 xfail、skip 或过滤；生产规则与 vendor 不改。
原新反例及 raw/唯一分解/因果证据继续保留，
不扩大为笼统上游缺陷或飞机整体豁免。本轮只在 02 FR-RULE-11 / AC-03 的允许集合补入
该具名限定，不实现 oracle 解释器；T-06 必须实施并真实重跑后才能完成验收。

## Q-014 [item10] 四项精确目标的具名 Claude 终审记录

**原待答登记：待 Claude 逐项答复，不以独立复核代替终审。** 2026-11-28，主人在
item10 `e200`、item13 `e199`、item12 `e205`、item14 `e206` 明确
“写到question里，后续claude回复”；协调者转交并汇总为请求 `msg_985daf247082`。
本节先保留该时点的未答问题、精确目标和已完成证据；后续明确答复另附。
Q-011 的主人 `e153`、Q-012 的主人 `e151` / 架构师 `msg_5251c2f31c5d` 既定裁决不撤销。

| 需 Claude 单独终审的对象 | 精确目标（不能换成旧短号或其他分支 tip） | 已有真实检查与独立结论 |
|---|---|---|
| T-09 观测隔离 / item14 | `d0bd3add97d6f7f06da1684c470c8a89eac523d7` | 专属 59 / 全仓 1473，四项退出 0，60 perf 默认排除；当时基线 `389dfdf588a64438e3a9e53a0abaadfa1e36cab7`；独立 59、444 前缀三座位、18 私有元数据扰动、3505 隐藏牌交换，无阻塞 |
| T-26 本地 TTS / item12 | `948662161221dc57e4b5f39e6896adabe4b8e168` | 四项 P2 已修，专属 137、真实 say 1、默认全仓 1591，四项退出 0；61 排除 = 60 perf + 1 已独跑 slow；独立最终 68 通过，原 F1～F4 关闭、无新增阻塞；旧 `fc007f6` / `55b0fcfa` 不作为最终目标 |
| T-08 SQLite / item13 | `2424c567697dd79cea8155cf2a785fc295fc4678` | 三项 P2 已修，专属 91 / 全仓 1545，四项退出 0、60 perf 排除；独立 47 + 11 组临时 DB 观测关闭原问题，无新阻塞；Q-012 格式已批准，只待实现终审 |
| Q-011 / Q-012 原文档及本次待答登记 / item10 | 原送审 `02f610ad0ad372007cf9d5bb67b9491bb7bc33f5`；该原变更 + 本次登记均需审，本次实际交付 tip 由 worker_done 给出 | 原文档全仓 1454、四项退出 0、60 perf 排除；独立文档结构/字段/冻结区核对无阻塞，原 02/05 最小补丁保留，不把尚未生成的新 SHA 写入自身 |

**必要复现与职责边界（以上独立结果由协调者转交，文档 worker 只读核对，不冒称重跑）：**

1. **T-09：** 在 `guoxiang/t09-observation` 上述目标，
   `uv run pytest tests/engine/test_observation.py` 为 59 通过；报告实际位于该分支
   `docs/reports/t09.md`。独立复核从合法事件前缀折叠状态，对三座位检查只暴露自己手牌、
   公开底牌/历史/剩余张数；扰动私有元数据或交换他家隐藏牌，玩家观测保持一致，裁判视图
   与玩家白名单分开。`build_observation(state, seat, *, budget: Budget)` 必传调用边界已算
   剩余快照，不读时钟、不扣预算、不回退 TurnStarted 初值；未声称工具/HTTP 鉴权已集成。
2. **T-26：** 在 `guoxiang/t26-tts` 上述目标，`uv run pytest tests/tts` 为 137 通过，
   `uv run pytest -o addopts='' -m slow tests/tts/test_local_say.py` 真实 1 通过；报告在该分支
   `docs/reports/t26.md`。独立最终 68 通过，复核 F1 的非法 UTF-8 启动前拒绝及超时/取消
   真实替身进程回收、F2 的整帧/block_align、F3 的 RIFF/JUNK 越界统一领域错误，以及 F4 的
   扩展 PCM `valid_bits=17/container=16`、`cbSize=0` 两个 72 字节反例。坏输入不发布
   WAV/包络缓存，普通 PCM 和合法扩展正例保留；原 F1～F4 均关闭，没有新增阻塞。
3. **T-08：** 在 `guoxiang/t08-store` 上述目标，`uv run pytest tests/store` 为 91 通过；
   报告在该分支 `docs/reports/t08.md`。独立 47 项与 11 组临时 DB 观测确认三项关闭：普通
   `task-bot/task-deal/task-track` 身份不被密钥前缀误改、含合成秘密的 SQL 标量原子拒绝且
   回滚后 WAL/主库无原文、每条连接启用 recursive_triggers 后两种 REPLACE 均不能改写
   既有历史，失败整批回滚；正常追加及重开保护仍正确。Q-012 不重新发起格式选择。
4. **文档：** 在 `guoxiang/parallel-workflow` 读取原 `02f610ad` 与 main 基线 `aa875cef`
   的 diff：02 只有 FR-RULE-11 / AC-03 两行 Q-004 规范归类差异澄清，10,000 局面、真实
   官方 oracle、未知差异失败保留；05 只有 v0.3 标题、§7 事件包装一句和一行示例。
   独立核对内层完整 wire Event、自身 type 与所有字段保留，meta/llm_call 及 §1～§6
   冻结区不变，Q-001～Q-010 未改，无结构/字段阻塞。原变更和本次登记一并待 Claude 审。

**逐项待答问题：** 请 Claude 对表中四行分别答“是否可排队合 main；若否，具体问题是
什么（目标文件/反例/所需修正）”。已通过独立复核只作为证据，不冒称 Claude 实跑新代码
或已经终审批准；以上目标尚未合 main，获准后仍需协调者唯一租约、最新 main 对齐及新 SHA 复验。

**后续明确终审安排（2026-11-28，覆盖“完全未答”状态）：** 架构师对请求
`msg_985daf247082` 已明确“基于独立复核证据认可本轮合入”，由协调者
`msg_776899d8d4e4` 转交，覆盖表中 T-09、T-26、T-08 和 Q-011/Q-012 原文档四项精确目标。
这是本轮终审机制及证据的明确认可，**不冒称架构师实际跑了新代码**；早先待答事实仍作历史。
T-26 唯一目标为表内完整 `948662161221dc57e4b5f39e6896adabe4b8e168`，架构师消息中的
短号 `9486622` 为笔误，不作为 git 目标，旧 `fc007f6` / `55b0fcfa` 也不替代最终目标。

协调者已授中央文档 worker 本轮唯一 main 合入租约，要求核对本次登记增量与实际新 tip，
保留原 `02f610ad` 的 02/05 补丁等价；仅中央文档先合，使后续分支可 rebase 取得新契约。
本轮不合 T-09/T-26/T-08 业务分支，不把认可写成这些任务已合 main/已完成；实际文档
tip、main SHA 和分支/main 复验由本次 worker_done 给出，合后即释放租约。

**实施状态补记（2026-11-28，仅同步已核实历史，不改变裁决）：**

- 前轮中央文档 `8299e7e42e66aa266c33e2ad51bee143c13c2129` 已实际合 main 并复验；
  见 PROGRESS“Q011/Q012裁决同步及待答登记”及该提交的 `docs/reports/parallel-workflow.md`。
- T-08 main `5c5f3a07120e2f93d39248c1feff5cc192d05caa` 已实际合入并复验；
  见 PROGRESS 的 T-08 记录和 main 中 `docs/reports/t08.md`。
- T-09 main `15671ff9cdb008c4ca3a01b9667054cc245b44f9` 已实际合入并复验；
  见 PROGRESS 的 T-09 记录和 main 中 `docs/reports/t09.md`。
- T-26 main `e85ba3d4b8bf30b1dfe4905b4a1e7d9d2ed707f4` 已实际合入并复验；
  见 PROGRESS 的 T-26 记录和 main 中 `docs/reports/t26.md`。

这些事实不表示 T-06 或 T-11 已完成：T-06 仍须实施独立新 tip 并验收，
T-11 真实重试/终态结算补问仍待 Claude，初答不等于该边界已完整解决。

**新增独立复核及主人默认队列授权（2026-11-28）：** 主人在 item11 `e319` / `e322`、
item17 `e318` / `e321` 明确默认继续/继续，由协调者转交；旧未答历史保留，
以下不是 Claude 亲审新 SHA 的声明，也不是实际合入结果：

- T-06 原审 `329594dd641f6c61238c2b36667bfaceadccbb27` 已获独立复核通过，主人默认
  授权据此排队合入。原报告实际位于 `guoxiang/t06-oracle` 该目标的 `docs/reports/t06.md`，
  固定官方、UD-001 严格三证/回归及原 10,000 + 44 / 配置 2 / Q-004 1 统计保留，
  新反例 UD 单列、未知 0 的证据不因此放宽；入队仍需最新 main 对齐及精确新 tip 复验。
- T-11 原审 `ce7228b1ae0e62440a36bdeac7058211f86e4e50` 独立 46 + 50 通过，主人默认
  授权统一公共导出、复验后排队合入。原报告实际位于 `guoxiang/t11-budget` 该目标的
  `docs/reports/t11.md`；预算、时钟及默认 request/attempt 内部模型证据不等于 T-10 或供应商
  集成完成，统一导出及合入前复验尚须由该卡原 worker 交付准确结果。

本轮 main 唯一租约已授 T-06 原作者，T-11 随后排队，中央只登记、不争抢；
实际合入 SHA、最终检查和任务状态仅在收到原 worker 真实报告后更新，不把排队授权写成已合入。
以上独立结论由协调者转交，中央只读核对原目标短报告，不冒称本轮重跑原审分支或 Claude 亲审。

**实际合入状态补记（2026-11-28，覆盖上述登记时的排队状态，不新增裁决）：**

- **T-06 已实际验收合入：** 原审 `329594dd641f6c61238c2b36667bfaceadccbb27`，
  对齐 main 后重放为 `bd5894ac09427b24c7f29ca42e5e1cdc655fd43c`，最终 main
  `57933798bf991bf870f09b904163730e28db9e4b`。原独立报告
  `t06-oracle-review-329594dd.md` 核对原反例、防伪、完整主体穷举和官方原生翻转；
  原 worker 最终分支/main 均实跑 oracle 126 及四项检查，退出码均 0，默认全仓
  1867 通过 / 61 排除 / 0 跳过。主对拍 10045 局面，配置 2 / 规范 1 / UD-001 1 /
  未知 0；原 10000 + 44 及严格证据边界保留。出处为 PROGRESS 第 26 行与 main 的
  `docs/reports/t06.md`，精确最终 SHA 和合后复验由协调者转交原 worker 交付确认。
- **T-11 已实际验收合入：** 原审 `ce7228b1ae0e62440a36bdeac7058211f86e4e50`，
  对齐 T-06 后重放为 `19366a3628b6190c5376ee6bb39f97df650f38cf`，14 项公共导出
  集成后的最终 main 为 `62d93785890366c90808cf534c146932323518c6`。原独立报告
  `t11-review-ce7228b1.md` 实跑 46 专属 + 50 探针（含 40 种子模型）无阻塞；原 worker
  最终分支/main 专属 46 和四项检查均退出 0，默认全仓 1913 通过 / 61 排除 / 0 跳过。
  出处为 PROGRESS 第 27 行与 main 的 `docs/reports/t11.md`，精确最终 SHA 和合后复验
  由协调者转交原 worker 交付确认；不表示 T-10 或真实供应商已集成。
- 以上两卡均依主人默认继续授权及独立证据验收，不冒称 Claude 亲审这些新 SHA；
  Q-015 初答、补问未获 Claude 答复的历史及主人授权默认内部模型的来源保持。
  两卡默认排除均为 perf 60 + slow 1，中央本轮不冒称重跑这些排除项或原审独立探针。
- **T-10 仅排队，尚未合入：** 原审 `383b88bddced6a4093351403c653c892f6ec5d8d`，
  独立报告 `t10-review-383b88b.md` 实跑 95 专属 + 9 组真实 SQLite/fold 探针通过，
  覆盖重复/跨座位隔离、重开归属、事务失败回滚与终局判罚等，无可操作阻塞；报告实际
  对照目标分支 `guoxiang/t10-submit` 的 `docs/reports/t10.md`。按主人 item18 e317/e320
  默认授权排队，六项公共导出、实际合入及 main 复验尚未发生，不能记为已完成。
  Q-016 仍只是已登记的内部默认，不扩 wire、不改 05；Q-017 的确切 overlay 形状仍待答。
  T-27 尚未获最终认可，不在前四项认可或本次 T-06/T-11 默认授权范围内。

**新增 Gemini 精确队列认可（2026-11-28）：** 架构师裁决 `msg_57070fea478a`
（答复请求 `msg_902d753afafc`）B/C/D 明确技术认可并批准本地串行队列，依次为：

| 顺序 | 任务 | 架构师只读核对的精确目标 |
|---|---|---|
| 1 | T-12 | `4d50718c1e0f6bafea25f4de2d6696fc219d079c` |
| 2 | T-19 | `6c69e06d9b6f0c51e74013d476dfc52d8fc62b55` |
| 3 | T-20 | `2f4097264735a347384b41f25d14506bbdb53b9c` |

这是队列许可，不是三卡已合入；架构师基于只读 diff/实现核查与独立报告作出判断，
未亲跑测试。逐支仍须对齐届时最新 main、真实专属验收与检查，由协调者授唯一租约后
本地串行合入，不 push/PR；本次中央文档 worker 无 main 租约，不写 PROGRESS、不合 main。
T-12 原 `d089f55` 的 10,000 局慢测仅在源码/测试/配置/锁文件依赖树等价时沿用，
不得声称在新文档 tip 重跑。T-20 的内部 `engine/budget.py` 有限计时扩展获实质批准；
rebase 至含 T-12/T-19 的 main 后及合入 main 后，须额外验证
`tests/engine/test_budget.py`、`test_budget_retry.py`、`test_budget_timing.py`（均在同目录），
以及 `tests/agents/bots`、`tests/engine/test_recovery.py`，证明旧 API 与恢复路径兼容。

**T-20 费用完整性的架构强约束：** 后续 T-15 赛事调度和费用上限检查必须显式检查
`cost_complete` 并 fail-closed。未知 usage 保持 `accounting.complete=false`、
`exact_cost_usd=null`、`cost_complete=false`；兼容标量 `cost_usd=0` 不能被当作已知零费用。
成功缺 usage 须暂停并阻断盲 resume；不将单实例、单 asyncio、每局每座位的交付扩大为
真实 SDK/网络/MCP/T-21、跨进程 pending 恢复或赛事全局总额已完成。
同消息 A 仅为 Q-017 外部字段许可；T-25 代码尚未完成/获准合入，须待批准文档落盘后
完成标准出口、真实验收和独立审查，不借 B/C/D 的队列许可放行。

**T-12 实际合入补记（2026-11-28，覆盖上一登记时的排队状态）：** 原审
`4d50718c1e0f6bafea25f4de2d6696fc219d079c` 对齐 main 后 tip 不变；仅追加进度和事实报告，
记录提交 `5c956962f406ab558ec4931c8f71e53cc2cc280b` 已精确 ff-only 合入，最终 main 为
`a615adbcab68cce58f05ea3ef10015adae0b9182`。出处为 PROGRESS 第 31 行、
`docs/reports/t12.md` 及独立报告 `t12-independent-rereview.md`；本次协调者派工明确转交
最终事实，架构批准仍是 `msg_57070fea478a`（答复请求 `msg_902d753afafc`）B。
原作者在最终分支及 main 两处均实跑专属 52、未改输入/期望的原反例 4、9 局 585 步探针
及四项/diff，全部退出 0；默认全量 2173 passed / 62 deselected。独立复核另有邻界 4
通过，不能混为架构师亲跑测试。慢测实跑仍绑定 `d089f55fc3ab2cbb118a0bdff948cc008a013743`
的 10,000 局 / 609,502 步 / 1589.145s；全 src/tests/pyproject.toml/uv.lock 依赖树逐 blob
等价，按批准保留，不冒称在后续文档 tip 重跑。T-12 已释放其唯一 main 租约；本次中央文档
获后续单独租约。T-19 → T-20 仍仅获队列批准、尚未合入；T-25 只有 Q-017 字段批准，
本次不宣称其标准出口已写或代码已认可，其它既有裁决保持。

**T-20 实际合入补记（2026-11-28，覆盖此前队列状态）：** 原审
`2f4097264735a347384b41f25d14506bbdb53b9c` 在干净 main 95d8ef26 上等价重放为
`69334fa55315d89cad6e4a2371651e861f5012e7`，六笔 range-diff 全为 `=`、24 个批准 blob 相同；
根 API 29 项含 T-20 的 24 项及 T-12 的 5 项，保留 bots 原入口和 T-19。精确快进
`2045cabfdf6d59bcccea05fb8cace99a77bc0a93` 后，最终 main 为
`dc736c873a26679e638c9e8cb386176200146a15`，出处为 PROGRESS 第 34 行、
`docs/reports/t20.md` 及作者 `final-verification.md`；本次正式派工转交最终成功及释放租约。
原作者在两次精确合入的最终分支/main 均实跑预算 61、T-12 兼容 52、agents 245（T-20
专属 142）、根公开 SQLite 调用探针、四项/diff，全部 exit 0；默认全量 2390 passed /
62 deselected，format 173、mypy 58。架构批准仍为 `msg_57070fea478a`，Gemini 只读未亲跑；
独立复核与作者四阶段实跑范围不混同，本文档 worker 不冒称重跑其专属探针。
T-20 已改变 engine/budget.py 的依赖树，当前 main 不再声称与 d089f55 万局慢测全树等价；
该慢测只保留原 SHA 历史证据，本次兼容通过不冒称重跑万局。T-15 必查 cost_complete 并
fail-closed 的约束保持，未知 usage 不能当已知零费用；不将本卡扩大为真实 SDK/HTTP/MCP
或整个 M4 联通。本次仅 Q-018/v0.5 文档获得后续单独租约，不替其它未审业务报完成。

## Q-015 [T-11] 预算分项、平台失败退还与暂停幂等边界

**原待答状态（历史）：待 Claude 答复，无新裁决。** 2026-11-28，协调者补充登记消息
`msg_4b890d090cf6`；当时已发送自含事实包给 Claude，未有答复，未新增主人问题。
登记时分支 `guoxiang/t11-budget` 的 HEAD 基线为 `aa875cefce06ff8a5136ba8bb8e548629520e97d`，
当时尚无实现；以下三问保留为原问题，不把当时建议倒写成已批准。

1. **调用总数与分项：** 02 FR-ENG-04 写总调用 20、查询 ≤16 / 提交 ≤2，05 §6.2
   只配置查询 16 / 提交 2。是否只实现这两分项（合计最多 18，因而总 20 自然不触发），
   无需新增字段？此处仅登记候选理解，尚未选择实现口径。
2. **平台失败与失败工具计数：** 02 FR-ENG-04 / FR-ENG-06 的平台故障不扣预算，
   与 05 §3 的失败工具也扣预算存在交集。`get_observation` 因平台失败而已扣次数时
   是否退还？比赛时间/调用次数如何处理，T-11 与调用边界各承担哪部分责任？
3. **内部暂停建议：** `suspend` / `resume` 是否应幂等，暂停期间是否拒绝计费且保持
   余额不变？目前只是待答建议，不将其写成已批准规则。

**最新状态：Claude 已明确裁决（2026-11-28）。** 来源为架构师对 `msg_430c928d2bd6`
的答复，由协调者 `msg_bda253d242dc` 转交、`msg_bfd056abe2b7` 明确中央只作登记。
以下为内部实施依据，不授权新增 wire 字段、事件、配置或公开入口：

1. **配额：** 查询最多 16、提交最多 2，不新增类别/字段；可有仅内部的 `total <= 20`
   断言，触发意味着内部缺陷。
2. **向主人告知的文档优先级解释：** 05 §3 按 02 FR-ENG-06 / T-11 解读，失败扣预算
   仅适用于玩家可归责失败；平台/供应商故障次数和时间均不扣。架构师定性为文档优先级
   解释，非需求变更；中央在此明确告知，不擅改 05 或扩大 02 语义。
3. **内部预留与结算：** T-11 提供 `reserve(call_id)`，之后恰好 `commit` 或 `rollback`
   之一；同一 call_id 幂等、commit/rollback 互斥，不能任意补偿。调用边界负责归责：
   平台故障 rollback、玩家失败 commit、未知默认 commit 并记录原因；重试复用 call_id。
   平台故障退避期间比赛时钟 suspended。T-11 仅提供可供调用边界使用的内部预算机制和
   明确参数/状态，不在本卡实现供应商或整个调用边界集成。
4. **暂停：** 幂等两态切换，不嵌套；suspended 期间 reserve/commit 明确报错，余额及
   时钟不变，rollback 允许；调用边界先 resume 再 charge。
5. **实施边界：** 保持假时钟、单调时间、实时余额快照和有意义的语义测试，不依赖未合
   T-08/T-09，不改 events/state/05/公共入口，不增 wire 字段或配置；确需这些变化先停下报告。
   T-11 原 worker 在同一工作区接续、保留已有 14 项计时部分，负责配额、幂等互斥、重试同 ID、
   归责、暂停/回滚、退避不耗时及快照测试。中央 worker 不接手 budget 实现；T-11 仍须专属
   与四项检查、最新 main 对齐和精确 SHA 交付，尚无本卡 main 租约，不宣称整卡完成。

### Q-015 补问：同一 call_id 回滚后的真实重试如何结算

**原待答状态（主人默认授权前的历史）：** 2026-11-28，协调者转交补问 `msg_85d6719df182`，
当时尚未返回 Claude 答复；以下保留当时事实及候选解释，不把历史建议或实现当作批准。
后续精简请求 `msg_5e5bac00bcf5` 当时也未答，由协调者 `msg_02c522db03ef` 转交；未答历史保留。
原 `msg_430c928d2bd6` 初答已确定的 16/2 配额、平台故障次数/时间免计费、暂停等边界不撤销。

**补问时的矛盾与实际路径（历史）：** 初答同时要求 `reserve(call_id)` 后 `commit` / `rollback` 恰好一终态、
同 ID 幂等互斥，平台故障 rollback，重试复用 call_id。若发生
`reserve(c1) → 平台故障 rollback(c1) → 真实再次执行成功 commit(c1)`，
最后的 commit 与同 ID 已有 rollback 终态相冲突。当时 T-11 终态实现拒绝后续 commit，
重复 reserve 只回旧结果，不能据此证明已经为真实再次执行预留并正确结算预算。

**已有阶段验证的限制：** 协调者转交的 T-11 阶段结果为 57 项定向 + AST 通过，
后续 37 项专属通过；这些通过不等于真实重试语义已经完整满足，也不表示 T-11 整卡完成。
此处不改实现、不重开任何 rollback 记录，不以文档分支检查通过替代业务场景验收。

**主人默认授权前的候选解释（历史，非 Claude 答复）：**

1. 同 ID 仅用于重复请求重放；真实新调用必须换 ID，明确与原“重试复用 call_id”的关系。
2. 逻辑 ID 复用，但引入仅内部的 attempt 终态，明确逻辑调用与尝试如何预留、结算及保持幂等。
3. 逻辑结算延迟到所有内部尝试结束，并明确平台失败/退避时间如何排除、何时进入唯一终态。

**原补问范围（历史）：** 请明确真正再次执行与同请求重放的区别、ID/终态归属及时间/次数结算边界。
当时未选方案，不新增 wire 字段、配置或 events/state 改动，不擅自重开已回滚记录；
T-11 的初答明确部分继续保留，T-11/T-06 均不因本登记而被宣称整卡完成。

**最新实施状态：主人授权协调者选择默认内部模型，并先查明确文档（2026-11-28）。**
主人在 item17 `e286` 原话：“按照你默认的想法继续进行即可，我也不知道如何回复你，
你可以看看文档里有没有写清楚”。由协调者 `msg_e5dbdd0f5b37` 转交；这份授权允许 T-11
继续内部实现，**不是 Claude 补问已答，也不是新代码已验收**，不再以全部等待答复为由停止。

**协调者已发给 T-11 的默认内部解释：**

1. 先查现有文档；若有更具体明确约定，T-11 先遵守并报告。没有更具体约定时按以下默认
   内部模型继续，不为普通 helper 命名再请主人选择。
2. 对外逻辑 `request_id` 在重试间稳定；内部 budget `attempt_id` 每次真正执行唯一。
   同一 attempt 的 reserve/commit/rollback 均幂等，commit/rollback 为互斥终态；平台失败 attempt 回滚后
   不重开，真实新 attempt 可成功，逻辑请求最多一次 commit 计费。成功重复请求只重放，
   不再次执行；pending attempt 期间不能并发新 attempt 绕过配额。
3. 回滚只归还本 attempt 实际预留/归责的时间和次数，不退其他成功调用、不倒退单调时间，
   不凭空补余额；不把更换内部 attempt 当作任意补偿或重开旧 rollback。
4. 既定查询 16 / 提交 2、平台免计费及原归责边界保持；玩家失败和未知结果按已定边界
   commit 并记录原因。暂停仍为幂等两态，暂停期间拒绝 reserve/commit、允许 rollback。
5. 不新增 wire、事件或配置字段，不改 events/state/公开协议；实现与专属测试仍归 T-11
   原 worker，完成后须按实际新 tip 验收，文档授权不等于 T-11 整卡完成。

**授权范围仅 item17 / Q-015：** Q-016 / T-10 仍待 Claude，`e286` 不授权 DUPLICATE
字段、05 修改或其他跨边界选择；Q-013、Q-014 及已合入事实不变，T-06/T-11/T-10 均不因
本次文档登记被宣称完成。

## Q-016 [T-10 / item18] 提交预检、幂等 owner 与事件边界

**原待答状态（主人 item18 默认继续授权前的历史）：** 2026-11-28，协调者集中登记消息
`msg_6d44fcc88cc5`；请 Claude 一次给出可实施的最小跨边界约定。
原作者基线 `e85ba3d4b8bf30b1dfe4905b4a1e7d9d2ed707f4`，已读需求/契约及真实
core、events/state/observation/store，当时尚未实现以下待定语义；以下保留原问题/建议，
不把历史提问倒写为 Claude 答复，本记录不修改协议。

1. **重复响应的确切形状：** 05 §3.6 要求同 request 返回原结果并附 DUPLICATE 标记，
   但 §3.5 响应没有该标记字段。请明确字段名/形状，不能把原成功结果改为失败。
   “可选 duplicate 标记”仅为建议，未选定字段；如需补 05，只能在 Claude 明确批准的
   最小版本修订范围内另行同步，本登记不添加 wire 字段。
2. **幂等、owner、过期及终局次序：** 原作者指出 03 §9.1 先查 game/request 幂等，
   §5.2 顺序相反，02 FR-ENG-03 又要求同 ID 返回首次结果。候选是重复优先于过期/终局，
   但可信 seat 必须匹配原 owner，跨 seat 猜中 request_id 不能拿到含 move 的旧响应。
   store 仅有 game/request/response、无 owner 列；已落 ActionPlayed/Rejected 可从
   事件 seat 核对，但若预检失败被缓存且无事件，则没有字段持久化 owner。
   请定上述次序及 owner 不匹配时使用的冻结错误；是否禁止预检失败缓存来避免新增 owner
   schema？若确需内部 owner 列，也须明确授权范围，不能自行造 wire 字段。
3. **预检与事件记录：** 05 §3 泛称每次工具（失败也算）写 ToolCalled，但本卡重放不能
   生成新事件；T-07 禁止终局追加，ActionRejected 仅当前本人 turn，ToolCalled 须为当前
   turn_id。候选为 DUPLICATE / STALE_TURN / NOT_YOUR_TURN / GAME_OVER 只返回，
   不追加 ToolCalled/ActionRejected、不扣非法次数、不缓存预检失败；真正进入当前回合的
   提交才记事件并原子缓存。请明确是否同意；若预检工具调用也要记录，请给终局可落地的
   事件位置及可信 turn 来源，不能让旧 turn 数据破坏 fold。
4. **多重错误与暂停顺序：** 旧 turn + 非本人时哪项先；`34` 既不在手里又非合法牌型时，
   NOT_IN_HAND 还是 INVALID_PATTERN 先？候选为固定预检次序后，规则按
   parse → 手牌 → 牌型 → 首出 PASS / 压制判断。SUSPENDED 尚无冻结工具原因，候选是
   可信边界阻止进入并内部领域报错，不新造 wire 原因或 ActionRejected；请定唯一顺序
   和暂停处理，不把上述候选当已批准实现。

**原提问范围（历史）：** 与 Q-015 / T-11 的真实重试 ID 边界分开；T-10 不 import 未合 T-11，
不实现时钟退款。原 worker 可做已定规则的单项验证及测试骨架，未定语义等明确答复。
请 Claude 标出需改变需求、因而必须主人批准的部分；普通内部 helper 签名按 03/04 合理设计，
不重复重开。本登记不修改 02/05/事件/存储 schema/公开入口，也不宣称 T-10 或 T-11 完成。

**最新实施状态：主人 item18 默认继续授权后采用协调者安全默认内部模型（2026-11-28）。**
主人 `e317` / `e320` 明确默认继续/继续，由协调者转交；这不是 Claude 亲审新 SHA 或
字段级协议答复，也不是 T-10 已完成。此前 Q-015 的 `e286` 仅属 item17 的范围限制保留，
此处依据新的 item18 授权继续内部实施，不将 `e286` 外推为 T-10 协议许可。

1. **可信重放：** 只有可信 owner 匹配才可优先重放原结果，顺序在过期/终局/暂停之前。
   不改变原响应字段或把原成功改为失败；duplicate 先是内部结果元数据，不在冻结 wire
   响应自增字段，不修改 05。
2. **归属证据：** 若既有持久证据不能无歧义恢复 owner，可采用最小内部 store 归属元数据
   及迁移；不得猜 owner，不得向跨 seat 请求泄露旧 move。跨 seat 拒绝为 NOT_YOUR_TURN，
   不借内部持久化增加 wire owner 字段。
3. **未缓存新请求预检：** 固定 GAME_OVER → STALE_TURN → NOT_YOUR_TURN；SUSPENDED
   不作新执行，但可信匹配的已有结果可只读重放。暂停状态下需新执行的请求以内部领域错误
   阻止，不造新的 wire 暂停原因。
4. **事件与处罚边界：** 未准入预检及重复重放不追加 ToolCalled/ActionRejected，
   不罚非法机会、不缓存；实际进入当前回合的提交才按既有事件/原子缓存边界处理。
5. **当前回合规则顺序：** parse → 在手 → classify → PASS / 压制。外部工具的
   DUPLICATE 字段映射仍留契约适配层，不把内部封装写成协议已扩展，05 保持原样。
6. **交付边界：** T-10 实现仍须验证，不因默认内部选择或当前文档登记报完成；
   不在本记录实施 store 迁移、事件、时钟退款或依赖未合 T-11 的集成。

## Q-017 [T-25] overlay 完整快照的 payload 字段级形状

**状态：已由 Gemini 架构师明确裁决，本次同步至 05 v0.4（2026-11-28）。**
批准来源为 `msg_57070fea478a`（答复请求 `msg_902d753afafc`）A；仅批准外部字段冻结
及中央文档最小补丁，不表示 T-25 代码已完成、已验收或获准合入。

**原待答登记（历史，以下问题及建议不是当前状态）：** 2026-11-28，来源为 T-25 原 ask
`msg_d76ae7cbab5f` 及协调者转交；收到真正答复后再更新，不以默认继续指令冒充字段冻结。

**已知契约与缺口：** 05 §5 要求 overlay payload 为完整牌桌快照，包含三家手牌文本、
剩余张数、上一手及比分，但尚无字段级形状。请 Claude 一次冻结以下唯一表达：

1. `hands` / `cards_left` 按 seat 的字典或数组究竟采用哪种形状，不能由两端各自猜测。
2. `last_move` 是否复用既有 Move + seat，以及缺省/无上一手的表达。
3. `scores`、轮次、终局 status 和初始空手状态的字段、类型及空值表达。

现有 RefereeView 含具体 card IDs、私有配置及历史，不能直接作为 overlay wire payload；
以上名字和复用建议只是待答问题，不新增 05 字段、不提交新的 payload 形状。

**T-25 协调者内部时序默认（不冒称 Claude 裁决）：** 思考时间先按秒归一化，采用
`think_ms = clamp(log1p(real_ms / 1000) * 1000, 800, 3000)`（输出毫秒）；slowmo 作用于
视觉，audio/subtitle 保持原速及真实长度，后续片段顺延；`set_taunt` 通过注入 provider
重合成。此处仅登记协调者内部默认，不改 audio payload，不代替本问题的字段级冻结，
不宣称 T-25 已完成。

**本次明确字段裁决（以 05 v0.4 §5 为标准出口）：**

1. overlay payload 必含且仅含 `status`、`landlord_seat`、`turn_id`、`seat`、`hands`、
   `cards_left`、`last_move`、`scores` 共 8 字段，禁止额外字段；不直接输出 RefereeView，
   不含 card IDs、`deal_id`/seed、配置或 `history`。
2. `status` 复用既有 `GameStatus.value` 六个大写值：`CREATED`、`DEALT`、`PLAYING`、
   `SUSPENDED`、`FINISHED`、`FORFEITED`。已核对实际枚举与状态折叠，无字段值/语义冲突。
   `landlord_seat` 是非 null 的整数座位 0/1/2，正式赛固定为 0。
3. `turn_id` 仅在 `PLAYING` 且 `turn_open=True`、以及保留原开放回合的 `SUSPENDED`
   为非负整数；`seat` 同时为当前/暂停行动座位 0/1/2。两字段严格同为非空或同为 null；
   `CREATED`、`DEALT`、`PLAYING` 回合间隙、`FINISHED`、`FORFEITED` 均为 null。
   不用 `seat` 表示判负责任方。
4. `hands` / `cards_left` 均为非 null 字典，必含且仅含字符串 seat 键 `"0"`、`"1"`、`"2"`。
   手牌按 §1 点数升序、单张一字符；空手必须为 `""`，不能用 `"PASS"`。
   张数为非负整数，恒等于手牌字符数。`CREATED` 三家空手、零张，由 status 与终局区分。
5. `last_move` 为 null 或仅含 `seat` 和嵌套 `move` 的对象；move 复用既有四字段 WireMove，
   不平铺、不加字段。只表示当前待压制的最近非 PASS 动作，单 PASS 不覆盖，连续两 PASS
   清空；发牌前、开局首出前也为空。暂停/两种终局原样保留彼时待压制动作，正常 FINISHED
   保留制胜非 PASS；暂停/判负若在首出或牌轮清空后则为空。
6. `scores` 为按 seat 顺序的三个整数正式分，非终局固定 `[0, 0, 0]`，终局直接取
   GameFinished/GameForfeited 的 scores；正式赛地主 ±2、农民各 ∓1、零和。不混表演分，
   未来展示表演分/倍数须另行升版本增加独立具名字段。
7. overlay 轨从 0 全覆盖至最终 duration_ms，start 严格有序、相邻首尾相接、不重叠、无间隙；
   零时长时间轴保留唯一 `start_ms=0, duration_ms=0` 初始快照。按左闭右开区间求值，
   `t == timeline.duration_ms` 命中末段，任意前后 seek 唯一还原快照。所有覆盖编辑顺延/改时后
   同步重算 overlay duration，继续保持首尾/连续不变式。

**内部时序确认：** Gemini 明确确认原协调者默认无冲突，直接沿用
`think_ms = clamp(1000 * ln(1 + real_ms / 1000), 800, 3000)`（输出毫秒）；slowmo 仅视觉，
audio 原速、subtitle 保持真实语音时长，后续片段顺延。`set_taunt` 经注入 provider 重合成；
不新增 `audio.rate`。既有 export 的音频 duration 等于 SpeechAudio duration、字幕位于
同事件同座位音频区间的约束保留，不借本记录修改其它轨道或 overrides 字段。

**落盘与验证边界：** 05 只将标题 v0.3 升至 v0.4，并扩展 §5 原 overlay 条目；
§1–4/§6–7、其它轨道/overrides 及 02/03/04/06、业务/测试/config 均不改。
裁决原示例王炸 `main_rank=13` 纠正为既有 Q-004 的 14，不修改规则；不复制原有时码空隙
和不符 20/17/17 的发牌文本。新完整示例由真实类型化事件经状态折叠生成，八段连续覆盖
0–6400ms，含 CREATED、DEALT、活动回合、PLAYING 间隙、暂停/恢复及 FORFEITED；另给零时长
CREATED 独立时间轴。已独立核验 JSON 可解析、8 字段/类型/len/非 PASS/正式分及 54 张物理牌。
T-25 作者待本批准文档落盘后才按标准出口实现，仍须真实验收、独立审查及后续架构把关。

## Q-018 [T-17] submit_action 的 DUPLICATE 对外 wire 表达

**状态：已由 Gemini 架构师明确裁决，本次同步至 05 v0.5（2026-11-28）。**
来源为 `msg_bc99685c007d`（答复协调者请求 `msg_91ae41a36d21`）；中央唯一文档写者落盘，
T-17 作者不改 05。本次是字段许可，不宣称工具代码完成或已合入。

1. 成功/失败响应外层统一定义可选 `duplicate: boolean`，Schema `default=false`、不列入
   required、不允许 null。所有非重放响应一律省略，不能输出 false；包括首次成功、首次进入
   回合的规则/预算失败、全部未缓存预检失败。
2. 仅可信 owner 的持久命中（`SubmissionResult.duplicate == True`），在首次响应副本外层
   仅加 `duplicate=true`；保留原 `ok`、`reason_code`、`move`、`game_over`、`message`、
   `attempts_left` 及所有其它原字段。成功仍成功，失败保留原规则/预算错误，不能把原因改成
   DUPLICATE；§3.6 的 DUPLICATE 只说明该标记，不是覆盖原 reason_code 的错误码。
3. 不改 action_requests 首次持久缓存，不追加 ToolCalled/ActionRejected，不扣 TurnBudget 或
   非法机会。Q-016 的可信 owner 重放优先级保持，优先于终局/过期/非本人/暂停。
4. 未缓存 GAME_OVER/STALE_TURN/NOT_YOUR_TURN 同 ID 重试仍实时预检，省略 duplicate；
   错 seat 猜 ID 只返回 NOT_YOUR_TURN、ok=false、attempts_left=0，省略该标记，不泄露原响应。
5. Pydantic 按条件显式排除非重放的 duplicate，不泛用 exclude_defaults=True，以免误删 ok
   等带默认值的必填字段。05 只改标题 v0.4→v0.5、§3.5 响应说明/重放示例、§3.6 单行；
   其余所有字节含 §5/Q-017 不变，既有裁决历史保留。
6. T-17 可按已冻口径实现、自测，合入前须 rebase 到含 05 v0.5 的最新 main 复验；T-28 若需
   工具响应类型，在最新 main 确定性生成，不手改生成产物。本轮文档 worker 无 main 租约。

**本轮合入衔接（2026-11-28）：** 上述“无 main 租约”属于原审准备时点；协调者已精确
核对 `0921c08da85e38876f5db345187e9995f7480957` 并在 T-20 最终成功且明确释放后，以本次
正式派工授中央文档唯一 main 租约。仅合入已审 v0.5；前端/工具线须以真实 main 中版本为准，
不把未合文件作为放行，不把文档合入说成 T-17/T-28 实现完成。

## Q-019 [T-24 / item29] WebSocket 握手、可信角色与来源边界

**状态：待 Gemini 答复，尚未获字段追加授权（2026-11-28）。** 来源为原 worker
`msg_8522b450a611` 及协调者转交；协调者向 Gemini 的正式请求消息 ID 待后续通知。
05 §4.3 已列导演 playhead/camera_override/load 与 event 推送，但未冻结浏览器 `/ws/sync`
握手鉴权的 header/query/subprotocol 选择、director 与独立 referee_token 的绑定、stage
凭证或 loopback 匿名边界、可信角色判定、允许的 Origin（本机 Vite/部署同源/缺 Origin
的 CLI 与测试）、拒绝/关闭代码，以及各角色可发送控制/接收 event 或只读广播的权限。
请给保持原消息字段的最小握手契约，防止玩家凭证冒充裁判或 stage 发控制；现有 server extra
与本机测试依赖已可用，缺口不归因于资源。作者先保留 identity resolver 注入并继续 HTTP/媒体；
本记录不替架构师选择鉴权形式，不改 05、不新增消息类型或假称批准。

**后续明确裁决（Q-019，2026-11-28）：** Gemini `msg_eeacda60113e`（答协调者请求
`msg_d603d01541b7`）已明确批准 Q-019/Q-020 的后续最小契约。上文待答为原登记历史，
此处只补来源及下一阶段：先将已审 Q-018/v0.5 落 main，v0.6 须另任务准备、精确文档核对
并另获合入许可；本任务不改 §4.3 握手/消息 wire，不新增权威机器 Schema，不宣称 T-24 完成。

**本次 v0.6 正式冻结（Q-019，2026-11-28）：** 完整依据 Gemini `msg_eeacda60113e`
（答协调者请求 `msg_d603d01541b7`），本次在已合 v0.5 后分支准备 05 v0.6；上文待答及
等待下一任务的状态保留为历史，不等于此分支已合 main 或 T-24 代码获准完成。

1. URL 必须显式带唯一 role=director/stage，缺省/重复/非法拒绝；token 禁止入 URL query。
   director 对应 §4.2 独立 referee_token，以 hmac.compare_digest 常时比较；浏览器用
   Sec-WebSocket-Protocol 列表 pkddz-sync.v1 与 pkddz-auth.<token>，非浏览器可用 Bearer，
   Bearer 可附或不附 sync 子协议。两方式同时提供必须完全一致；只回显 sync，不回显或记录
   auth 子协议；player_token、空或错凭证拒绝且不降级 stage，不新增认证消息类型。
2. stage 只允许对端 127.0.0.1/::1/localhost/本地 ASGI testclient 匿名只读，非本机拒绝，
   不信任 X-Forwarded-For，不另造常驻密钥；带有效 referee_token 仍不能升权。
   有 Origin 时只允许 http/https 且主机为 localhost/127.0.0.1/::1（任意端口）；无 Origin
   只允许上述本机对端，非本机拒绝。
3. accept 前缺/重复/非法 role 为 HTTP400，director 凭证缺/错/player 为401，非法 Origin
   或非本机 stage 为403；建连后非文本帧/非法 JSON 为1003，stage 上行或 director 不符合
   Schema/允许方向为1008；违规消息不广播。
4. director 只发送 playhead/camera_override/load，校验后广播给全部 stage；stage 无发送权，
   只收这三类控制广播、不收 event；event 仅 server→director。消息形状采用 Q-020 四分支，
   Schema 验形状不替代角色/方向权限。§4.2 HTTP 路由不变，匿名 timeline HTTP 须后续另议。

## Q-020 [T-28 / item26] Timeline 等命名 Schema 的唯一权威源

**状态：待 Gemini 答复，尚未获字段追加授权（2026-11-28）。** 来源为原 worker
`msg_5cc1faf4eb84` 及协调者转交；协调者向 Gemini 的正式请求消息 ID 待后续通知。
Event 已有公开 Pydantic，RefereeView 可由真实 build_referee_view 的 TypedDict 导出，overlay
有 Q-017 八字段；其余 Timeline/Clip/OverrideFile/WsMessage 尚缺完整权威命名 Schema。
请给或指明 Timeline、按 track 对应的 Clip payload（尤其 fx/sfx/pause）、Marker/kind、六种
override op 判别联合、四类 WS（含 event）的必填/可选/extra/null/枚举/边界规则，作为 Python
只读导出及 TS 确定性生成的唯一源；不得凭带省略号的示例猜全协议、手写 TS 或 any 冒充生成。
优先复用 05 和 T-27 audio/subtitle 约束，Q-017 原样保留；若 fx/sfx/pause 属后续未定部分，
请明确保守 JSON payload 类型和禁止推断边界。可只读核实 T-25 尚未交付的实现/报告，不能
把该实现当批准契约；前端继续壳和已明确类型生成，不扩 Three/VRM/播放器或声称缺失项完成。
本记录不改 05，不指定未来版本/字段；待明确裁决后由协调者给同一文档写者追加范围。

**后续明确裁决（Q-020，2026-11-28）：** 已收到同一 Gemini `msg_eeacda60113e`
（答 `msg_d603d01541b7`）；上文待答为当时历史。获准的下一阶段为 v0.6 文档及权威机器
Schema，须在 v0.5 实际合入后另任务准备、精确核对并另授合入；本轮不落该 Schema、
不改 §5/Q-017 或其余 wire，不以未合类型文件放行 T-28，也不宣称 T-25/T-28 已验收。

**本次 v0.6 正式冻结（Q-020，2026-11-28）：** 同一 Gemini `msg_eeacda60113e`
（答 `msg_d603d01541b7`）为唯一完整依据。新增 `docs/schemas/wire-v0.6.schema.json`，
Draft 2020-12 / urn:pkddz:wire:v0.6，六命名出口 Timeline/Clip/Marker/OverrideFile/WsMessage/
OverlayPayload；以下完整边界同步 05 §4.3/§5，旧待答历史保留。

1. 结构对象全部字段必填、extra forbid（additionalProperties=false），仅明确列出的值允许
   null；sfx 通用内容、递归 JsonValue 和真实 Event 既有任意 JSON 容器保留原定义。
   所有数值有限，输入拒 NaN/Infinity，运行时拒非有限及解码溢出，不添加任意巨大上限。
   Schema integer 排除 bool；真实 Event 严格类型及自定义验证仍由实际 TypeAdapter 负责。
2. SeatIndex 为整数0/1/2；CameraPreset=wide/top/closeup_0/closeup_1/closeup_2，
   AnimName=idle/think/play_card/smug/shocked/win/lose，
   FxName=bomb/rocket/plane/spring/alert_two/alert_one；12轨为 camera、anim:0/1/2、fx、
   overlay、subtitle、audio:0/1/2、sfx、pause，不增枚举。
3. Timeline：非空 game_id、rev整数≥1、duration_ms整数≥0、固定3个 SeatPresentation、
   非空 Clip 数组、Marker 数组（无标记=[]）；seat 必须唯一覆盖0/1/2，至少含初始 overlay。
   SeatPresentation 必有 seat及字符串agent_id/display_name/character/voice；Marker 必有
   t_ms整数≥0、label字符串、kind唯一highlight（default注解不免除必填）。
4. Clip 六外层字段均必填：非空id、event_seq整数≥0、track、start_ms整数≥0、duration_ms
   整数≥0及payload，严格按12轨判别。camera={preset,transition_ms整数≥0}，anim={anim}，
   audio={src字符串,envelope字符串}，subtitle={seat,text字符串}，fx={fx}，pause={}，
   留白只由外层时长承载；overlay 原样 Q-017 八字段/全部语义。sfx 是递归JsonValue对象，
   TS为Record<string,JsonValue>，禁止any或推断固定素材字段，待未来升版再收紧。
5. OverrideFile 必有 base_rev整数≥1、edits数组（允许空）；六个op严格联合，每支必有
   event_seq整数≥0：set_camera另需preset；set_taunt需text字符串；insert_pause需after布尔/
   duration_ms整数≥0；slowmo需有限rate（0<rate≤1）；set_think_ms需duration_ms整数≥0；
   add_marker需label字符串，均禁止extra。
6. WsMessage 四分支全部字段必填/extra forbid：playhead含type、非空game_id、timeline_rev
   整数≥1、playing布尔、t_ms整数≥0、rate有限数0.5～8、sent_at整数≥0；camera_override含
   type/camera（CameraPreset或null，null清手动覆盖）；load含type/非空game_id/timeline_rev
   整数≥1；event含type/非空game_id/真实Event，外层game_id须与事件一致。
7. Event 十分支和所需32定义只读导出真实 TypeAdapter(Event)，不手写猜事件、不改engine；
   联合要求type标签，现有模型的default注解不取消判别标签要求。UTC时间、seat_map和事件
   自定义验证仍调用真实类型；RefereeView须由T-28只读真实TypedDict导出，本文件不造副本。
8. Schema 验结构不等于全语义：仍独立核验三席唯一、手牌文本长度/张数、状态与活动回合/
   turn_id/seat配对、last_move保留及正式分、event.game_id一致、overlay连续/不重叠/
   零时长/seek端点/所有编辑后重算；机器源$comment显式列出，不虚称Schema全部强制。
   T-27音频/字幕原约束保持；Q-017/Q-018既有字节原样保留。
9. 本轮只改05标题v0.6、§4.3和§5新增表、Q-019/Q-020追加记录、机器源及本次短报告，
   无main租约、不写PROGRESS。待独立Schema/文档精确复核并另授租约后才能合入；T-28仍须
   等权威机器文件真实落main，再以Event/RefereeView/机器源确定性生成types.ts且重复零diff。
   T-24/T-25/T-28现存实现不是契约来源，本记录不宣称其代码已交付通过或完成。

**v0.6 精确复核与本轮合入衔接（2026-11-28）：** 原审
`a582f0d7d6a068d7e8b4fb5a6bf9abc259279e60` 已经独立 Schema/文档完整复核无阻塞，
协调者读报告后以本次正式派工授唯一 main 租约；原“无租约/待复核”为准备阶段历史。
独立报告 `q019-q020-review-a582f0d/review.md` 的 1345 结构例、75 真实 fold 前缀和
13856 seek 点为独立实跑；不混为作者原 865 结构例/37 前缀/20203 seek 点，也不冒称
Gemini 亲跑。冻结依据仍是 `msg_eeacda60113e`（答 `msg_d603d01541b7`），本轮不改机器源。
独立信息项 I1 非阻塞：真实 RefereeView 的 Pydantic JsonValue 别名当前导出为空 Schema，
T-28 须按真实 TypedDict 注解及权威机器源递归 JsonValue 处理，避免同名冲突，不生成为 any；
本轮不修改真实模型或冻结文件。T-28 仅在收到真实 main 精确 SHA 后继续最终生成，T-25 也须
等权威机器源实际存在才最终集成，二者及 T-24 仍独立验收，不算本次文档完成的业务代码。
本轮仅落 v0.6；Q-021/v0.7 留下一任务，Q-022 纯内部事项更后登记，本次不添加其字段/记录。

## Q-021 [T-24 / item29] 覆盖发布不确定 503、隔离与可见回滚持久边界

**状态：已由 Gemini 明确裁决，本次仅分支准备 05 v0.7（2026-11-28）。** 来源为
`msg_6c308312ae8f`（答协调者请求 `msg_e3fe52da6651`）。前置 v0.6 和权威机器源已真实
合 main `9056f3fe9972e28886f4752812d324f7c9c16589`；上文“下一任务”保留为历史，不夹入
v0.6。仅改 05 标题及 §4.2 追加说明，v0.6 Schema/Timeline/OverrideFile/WsMessage 均不变。

1. 维持 HTTP503 和 `{detail: str}`，只新增唯一静态值 `Override publication outcome uncertain`，
   无新状态字段、密钥或本机路径。普通 `Resource unavailable` 仅在确证未发布，或发布
   replace 后 dir fsync 失败、回滚 replace/unlink 成功且可见旧版本/首次不存在已核验恢复
   时使用。不确定 detail 仅用于 replace 已改变目录项、发布 dir fsync 失败且回滚操作本身
   失败或无法核验恢复，以及该不确定局后续受影响请求。
2. 按 game_id 隔离后，该局 GET timeline / PUT overrides 必须 fail-closed、不确定503；
   不写 events、不造 rev、不影响裁判其它只读 games/{id}/events 或其它 game。
   立即登记进程内隔离集合，标记落盘失败也不放行当前进程。
3. 同覆盖目录内部标记经安全 game_id 校验，以 temp/fsync/replace/dir fsync 尽力持久化，
   只存无秘密最小事实 JSON 并保留已有备份；每次 GET timeline / PUT overrides 检查内存集合
   或标记存在/损坏/不可读，任一命中均 fail-closed，包括跨重启检查。标记不是外部字段。
4. 禁止自动覆盖修复或盲重试；本机人工核查目标覆盖文件、标记及备份，确认恢复目标后
   显式移除标记及多余备份，再恢复该局访问；不新增 HTTP 恢复接口。
5. 若回滚 replace/unlink 成功，且当前目录旧 inode/首次不存在已核验恢复，仅回滚后
   dir fsync 失败，可普通503且不触发运行时隔离。日志/错误记录同时保留原始发布和回滚后
   两项 dir fsync 故障；只保证当前运行时可见旧版本，不承诺断电/崩溃目录项持久性。
6. 四种备份释放边界：正常发布及发布 dir fsync 成功可删；备份被 replace 原子消费回目标
   无需再删；保留独立备份且回滚后 dir fsync 成功可删；回滚后 dir fsync 失败且独立备份
   仍在则禁止立即删除，保留至后续目录持久化确认成功（如下一次成功发布或显式持久化清理）
   后才释放，不能在活跃磁盘 EIO 时毁掉最后已知完好副本。不确定分支已有备份必须保留。
7. 本批准仅外部语义及文档边界，不批准旧交付 `290128a`；T-24 作者须完成 F1/F2/F3 修复与
   回归，按新精确 SHA 独立复核及架构审批，作者不改 05。本轮文档无 main 租约、不写
   PROGRESS，待精确核对再另授合入；不要求 T-25/T-28 无故改变 v0.6 冻结类型。

**Q-021 本轮合入衔接（2026-11-28）：** 上述仅准备分支/无租约为原审时点历史。
协调者已完整核对 `1f6b6560602c389e3d81d209dd03350d266160fc` 的三文档 diff、逐项裁决、
保护范围/2JSON/Schema哈希/diff，并在 T-25 已合入
`3756279d9adefea690f083a4fe63e390f0fa386d` 且明确释放租约后，正式授本轮唯一 main 租约。
T-25 实际合入出处为 PROGRESS 第37行和 `docs/reports/t25.md`；本轮完整继承其实现及导出，
不以本次文档字段批准冒称 T-24 旧/新代码已获独立复审或架构终审。冻结批准仍来自
`msg_6c308312ae8f`（答 `msg_e3fe52da6651`）；Q-022 内部登记留另任务，本轮不添加。

**Q-021 已实际落盘及复验（2026-11-28）：** 记录提交
`3e2adf5c9e96315093fcc227938dbe62ca58cd09` 已在干净 main3756279d 上精确 ff-only 合入，
05 v0.7 及 Q-021 已真实落 main；上文准备阶段状态不代表仍未核对或仍未落盘。
该精确 tip 的分支与合后 main 均实跑四项/diff、2JSON/7情形/4备份规则/30边界和保护核验，
全部 exit0；两处均 format195、mypy67、2479 passed/62 deselected/0 skipped。
05 与原审 blob49112099 相同，v0.6机器源字节及hash不变，唯一非T进度为第38行。
本次只补上述已发生事实；最终记录 tip 及其分支/main 再次实测和租约释放随 worker_done。
T-24 仍须按新精确 SHA 独立复审与架构终审后另行入队，文档已合不等于其业务合入许可。

## Q-022 [T-17 / item28] 内部可信绑定、全区间执行 scope 与已知参数失败

**状态：内部方案已裁决，探针适配材料仅静态核准；修复源码尚待独立复审和架构终审。**
前置 Q-021/v0.7 已真实合 main `04a369c309edebead2a4ab2d4d049b6bc267848b`，本次才串行
追加 Q-022。此为纯内部边界，不升 05、不加外部 wire/事件/DB schema，也不批准原交付
`b2b8c9de298010283376e8826090827a6202b8ba` 或把尚未审完的新代码记为 T-17 完成/可合入。

**完整来源与有效次序（后答修正前答）：**

| 来源 | 请求/答复 | 本次登记效力 |
|---|---|---|
| Gemini 初答 | `msg_e1fbd5ec9935` → `msg_99f9fce9c335` | 可信 engine/连接/局与生命周期、执行 scope、输入失败和安全边界；其中全局所有权/锁方案已由后答撤回 |
| Gemini 补充 | `msg_222d1953059e` → `msg_1bf96ae6d9fa` | 新增 record_input_failure；tool_called 保持原样；实例 claim 与当前 Task 身份锁替代旧全局方案；原先两处期望适配及最小 binding 支撑 |
| Gemini 账户见证补充 | `msg_d2b3646f7f7a` → `msg_388d9a8e9c8c` | 新增只读 account/context_account 见证和第四个既有文件最小授权，关闭态不建户、provider 强身份核验 |
| 协调者终态幂等澄清 | 问 `msg_db030dca6414`，回信 `msg_c81c28b49475` | 审计“同 ID 后续合法执行”建议不覆盖 Q-015；已确证 COMMITTED 只安全重放既有失败，新 ID 才作纠正请求 |
| 协调者第三处测试语义同步 | `msg_6c2d57c62fe4` | seat extra 原 ValidationError 期望精确改为 ToolInputError，并增强原身份/计费/失败事实断言；不是原 Gemini“两处”之外的任意适配许可 |
| 独立材料静态审计 | `t17-adaptation-audit/review.md` | 仅核准精确哈希材料的逐行 diff/AST/计数/原材料保存性，不运行修复代码或37项pytest，不关闭F1–F7，不授main租约 |

**已撤回项（历史，不再可选）：** 初答的模块级 WeakKeyDictionary 运行时注册表及
ContextVar 持锁追踪方案，已被 `msg_1bf96ae6d9fa` 明确撤回；原“三个既有文件/两处适配、
其余35”的阶段口径亦不是最终完整范围。最终只用下述实例所有权、Task 对象身份锁和
四文件见证方案，不能把旧全局方案与新实例方案并列为可选实现。

**最终有效内部边界：**

1. **真实 engine / connection / game 与唯一运行时。** GameEngine 只读提供 game_id、
   connection；PlayerTools 构造必须满足 `connection is engine.connection` 及 game_id 相等，
   事件内容相等不能替代真实连接身份。GameEngine 实例的 `_tools_owner: object | None`
   初始为 None，`claim_runtime(owner)` 首次绑定、同 owner 幂等、不同 owner 立即
   GameBoundaryError。PlayerTools 调用 engine.claim_runtime(self)，随 engine 生命周期回收，
   保证唯一锁与三席 OffTurnQueries，不允许重复实例重置非本人10次配额；无全局注册表、
   猴子补丁或跨包私属性读取，不把 owner 写进状态/事件/wire。
2. **真实账户只读见证与开放回合钉扎。** ExecutionContext 增可选只读
   `account: TurnBudget | None = None`，非 None 的 __post_init__ 必须校验 TurnBudget 实例，
   否则 GameBoundaryError；只作内存身份见证，绝不序列化。GameEngine 的
   `context_account(state: GameState | None = None) -> TurnBudget | None` 取指定 state 或当前
   state，仅 `target.turn is not None and target.turn_open` 时调用 `_snapshot(target)` 取并
   校验 account；CREATED/DEALT、PLAYING 关闭间隙、FINISHED/FORFEITED 直接返回 None，
   绝不为窥探关闭态账户调用 snapshot 建户。
   PlayerTools.turn_budget() 及桥构造/执行前要求开放回合，None witness 必须 fail-closed，
   不能用 Budget 数值相等或私有 `_snapshot` 读取替代；强制 `budget_provider(state) is
   engine.context_account(state)`，并与本开放 `(turn_id, seat)` 已钉扎账户 is 一致，替换或
   fresh provider 立即拒绝，不能绕过16次查询。新回合按新见证钉扎；关库重建引擎/恢复账户
   后新 PlayerTools 重新 claim 并核对见证。SUSPENDED 仍开放且时间冻结，沿用原账户；
   不为免费预检/可信缓存重放破坏 Q-016/Q-018 或在关闭态建下一回合账户。
3. **生命周期七项固定绑定。** 冻结 LifecycleBinding(game_id, turn_id, seat, engine,
   connection, lock, budget)，ToolLifecycle 暴露只读 binding。桥构造及每次 prepare、dispatch、
   fault、suspend、resume 在任何副作用前核对局/回合/席值，以及 engine/真实connection/
   lock/budget 对象身份 is；同时要求 session.tools.turn_budget() is self.budget，provider/
   context witness/已钉扎账户一致。错局、错连接、错锁、错账户、旧桥或换账户均 fail-closed，
   不能只在 prepare 检查而让旧桥生命周期仍生效；本卡不实现 T-22 token 鉴权。
4. **实例 Task 对象身份重入锁。** PlayerTools 实例持有 asyncio.Lock、只读 lock 属性、
   `_lock_owner: asyncio.Task[object] | None` 和 `_lock_depth`；acquire_lock 严格比较
   `_lock_owner is asyncio.current_task()`，无 running task 抛 GameBoundaryError。同一 Task
   才能嵌套重入并增减深度，深度归零清 owner 并释放锁；子 Task 即便继承上下文也拥有不同
   Task 对象，必须正常等待，不继承持锁权。该唯一锁串行化 T-20 与独立 dispatch 混合入口。
5. **T-20 可选全尝试 scope。** PlayerBoundary 可选
   `execution_scope() -> AbstractAsyncContextManager[None]`；缺钩子用空异步上下文，保持既有
   T-20 调用兼容。单次尝试把 prepare → 若无结果则 reserve → dispatch → commit/rollback
   整体置于同 scope。COMMITTED 先查本地 `_results`；本地缺失时在同锁内再调用 prepare，
   从可信持久 owner 缓存恢复，仍无结果则 UncertainExecutionError，不换新 attempt 盲重试。
   RetryableProviderError 在 scope 内完成 rollback 后退出锁，RetryRunner 的暂停/退避/恢复
   等待在锁外，下一尝试重新进入并重跑 prepare；不修改原预算、归责或重试语义。
6. **safe_json 与安全输入。** 落盘/预检前复用 T-20 safe_json 的凭据键、sk-/AIza 前缀及
   显式秘密规则；结构性 submit_action request_id 命中秘密规则时提前安全拒绝，不让原标量
   进 action_requests，也不能用 [REDACTED] 身份破坏 owner 匹配。失败 ToolCalled.args 仅落
   脱敏副本，不能直写原 dict(args)。ToolInputError 使用固定安全摘要，不回显原输入，
   不保留携秘密 ValidationError 的 cause/context/notes/异常组等图；沿既有 T-20 安全边界处理。
7. **已准入 schema 失败仅归责一次。** 身份/回合/幂等安全预检先于完整参数 schema：
   GAME_OVER/STALE_TURN/NOT_YOUR_TURN 未准入以及可信 owner 重放，仍免费、不落事件。
   真正当前本人开放回合的 submit_action（如非法 emotion）、四查询（如 extra 字段）schema
   失败，按唯一 TurnBudget（非本回合则原 OffTurnQueries）记一次 PLAYER_FAILURE 和一条
   安全 ToolCalled(ok=false)；不写 ActionRejected、不扣规则非法机会、不造 PARSE_ERROR、
   不写 action_requests 缓存。独立 PlayerSession.dispatch 完成失败事实/计费后抛安全
   ToolInputError；桥仅捕获明确已知且已安全记录的该错误，返回内部 ToolResult：
   outcome=CallOutcome.PLAYER_FAILURE、accepted=False、terminal=False，ToolExecution 唯一
   结算并放入 `_results`，不得二次扣费、进 UNKNOWN、暂停或 resume 死循环。内部 response 为：

```json
{"ok": false, "error": "INVALID_TOOL_ARGUMENTS", "message": "参数无效"}
```

   此 JSON 仅供模型对话内部纠正，不是新增05外部query/HTTP/MCP wire，不伪造规则reason_code；
   未来 T-22 按标准 HTTP400/422 或 MCP -32602 映射。真正未知 CancelledError、未分类IO/DB/
   内部崩溃继续原 T-20 UNKNOWN＋暂停＋禁止新 attempt 盲重试，不能冒充已知参数失败。
8. **专用失败提交事实入口。** 原 GameEngine.tool_called 保持无条件拒绝 submit_action。
   game.py 新增 `async record_input_failure(self, call: ToolCall) -> GameState`，在引擎自身
   `_lock` 内经真实 load_state/EventBatch/persist/fold 原子处理；必须 _validate_seat、
   call.tool==submit_action、call.ok is False、PLAYING 开放回合且为 state.next_seat。
   仅记脱敏 ToolCalled；batch.context.fault 非 None 时走已有 GameForfeited 判负路径。
   不加 ActionRejected、不写 action_requests、不扣规则非法机会，T-17 禁止私写 store。
9. **已结算逻辑 ID 的协调者澄清。** msg_c81c28b49475 明确：对已确证唯一 T-11 逻辑 ID
   （如 submit:<request_id>）COMMITTED 为已知 PLAYER_FAILURE 且 T-20 已有安全内部结果的
   调用，同 ID 只安全重放既有失败，不再次执行/扣费/commit；纠正用新 request_id/新逻辑请求，
   按原规则计费。schema 失败不写 action_requests 不代表可重开已结算终态，不允许更换
   attempt 盲执行、制造新外部 wire 身份或改 Q-015。未证结果仍 fail-closed，不凭此虚构
   跨重启恢复证据，也不削弱持久 owner 核验。审计“同ID后续合法执行”建议不是新产品要求。

**最终四个跨卡既有文件最小授权（仅归 T-17 作者实施，本次文档 worker 不写代码）：**

| 文件 | 唯一获准追加范围 |
|---|---|
| `src/pkddz/engine/game_context.py` | ExecutionContext.account 默认None及 __post_init__ 类型检查 |
| `src/pkddz/engine/game.py` | 只读game_id/connection、实例claim_runtime/_tools_owner、record_input_failure、只读context_account及关闭态防建户 |
| `src/pkddz/agents/agent_types.py` | PlayerBoundary 可选execution_scope协议约定 |
| `src/pkddz/agents/agent_execution.py` | 可选scope全区间临界区及COMMITTED持久owner缓存恢复 |

T-17 自身卡范围照旧；不得外扩到 BotDriver（agents/bots/driver.py）、base.py、agent_retry.py、
budget.py、events.py、state.py、store/*、任何根 __init__.py、05或机器Schema。

**原证据、获准适配与尚未完成验收：** 原 b2b8c9d 独立预审 **23 passed / 14 failed**
保留，F1–F7 尚不能报关闭。原材料/输入/旧期望/日志及 SHA-256 不动，只能以有逐行 diff 的
冻结副本作下述适配，并由原独立审查者审其合法性、在最终新 SHA 独立执行：

| 获准适配 | 攻击输入/身份必须保留 | 新期望及增强事实 |
|---|---|---|
| F3 test_sensitive_request_id_cannot_break_owner_replay | 原秘密ID sk-IndependentRequestOnly 不变 | 提前安全 ToolInputError；无 ToolCalled/ActionPlayed/原ID缓存或原标量落SQL，不回显秘密；不能仍要求旧“成功后重放” |
| F7 test_t20_known_shape_failure_is_not_unknown | 原 get_observation + extra=invalid 不变 | 桥返回上述可纠正PLAYER_FAILURE；唯一reservation/COMMITTED/PLAYER_FAILURE断言保留且可用新ID纠正；独立入口仍ToolInputError、未知异常边界不变 |
| 第三处 test_session_cross_game_and_seat_extra_rejected | 前三身份断言及 submit 的 seat=2 攻击不变 | 按msg_6c2d57c62fe4只将最后ValidationError精确改为单一ToolInputError，不扩大异常tuple；增强可信LANDLORD、submits_left=1、唯一PLAYER_FAILURE、一条可信席ToolCalled(false)、无ActionRejected及cause/context为空 |

支撑仅补 ExecutionContext(..., account=...) 和只读 LifecycleBinding 七字段直出；binding 从原
实例字段返回，不能刷新为“正确”账户来洗掉错局、错账户、后替换账户、双库、fresh provider
或并发攻击。静态审计核准为 **31函数/37实例，28函数/34实例原样＋3个单实例获准适配**；
原失败12条原样＋2条协议适配、原通过22实例原样＋1条机械适配。原 addendum“其余35”只属
两处适配时的历史计数；最终口径是 **34 原样 + 3 已批准适配**，不是原字面37全绿。

独立 `t17-adaptation-audit/review.md` 仅静态核对哈希、逐行diff、AST与材料保存性，记录原
17/17清单、适配4/4项及目录前后不变；未运行修复源码或pytest。两原/两适配锚点为：

| 文件 | 原 SHA-256 | 适配 SHA-256 |
|---|---|---|
| probe_support.py | `7206d8b141b43aa23b37f068c4058eca19c55dfd204e6529bbbd5042cfee1401` | `468cbb1aec4233edab4e75da1376b63762e6f04104450fd97a8eda534793ffd2` |
| test_independent.py | `1d756171e2c01745e5e70293f2f5ad6603c57cd2a74aea2742c42142458e4212` | `801df21bcec02badbef27e71c65c2c16d0a7fa057391b9771ef9808d4edc9135` |

作者“适配37通过”仅为作者自测证据，不是该静态审计独立执行结果，不表示原14失败已独立
转绿或7问题关闭。审计§5其它邻界建议只供后续源码复审参考，不据此增加未正式批准的产品
要求；尤其不能用“同ID后续合法执行”覆盖上述协调者澄清与Q-015。

**后续代码回归与复审门槛仍完整保留：** 新精确 SHA 须跑 T-17 专测、最终获准适配37项，
补测 record_input_failure、子Task隔离、claim_runtime，以及账户见证补充明确的稳定错账户
但数值相同、正确同账户共享、换回合/关库重建见证重绑、旧桥五动作副作用前拒绝四类邻界。
强回归 T-10 `tests/engine/test_game*.py`、T-11 `tests/engine/test_budget*.py`、T-12
`tests/agents/bots`＋`tests/engine/test_recovery.py`、T-20 `tests/agents/test_base*.py` 及全仓四项，
再交原独立审查者与架构师终审；不能因支撑补account就宣称旧调用方兼容已验。修复触及
engine blob，原T-12万局仅保留原SHA历史证据，不再声称依赖树逐字节相同。

本轮仅追加本问题及短报告，05仍v0.7、机器源/PROGRESS不动，无main租约；派工时T-15为唯一
main合入者，其合入事实仅收到真实回执后另记。本次不记T-15已合，不做付费/模型调用，不把
内部裁决、协调者测试语义同步、材料静态核准、作者自测或未来源码复审混为一项验收。

**原审核对通过与本轮合入事实登记（2026-11-28，保留以上准备阶段原文）：**
协调者对原审 `156720e725bd010b5fafb8490e439d090266d0dd`（基线
`3cc3a88015dfb4b4f838b533685b0c57252764f1`）完整两文档diff/来源核对及轻量检查均退出0，
记录为 `q022-coordinator-document-review.md` 与 `check-q022-doc.py`；这只是文档核对，
没有把原审2564默认测试或架构/代码验收冒记为协调者亲跑。
本轮正式派工已确认 T-15 真实合 main `3cc3a88015dfb4b4f838b533685b0c57252764f1`，
并明确释放 main/CLI 租约；此前“尚未收到回执”只属准备阶段历史。本轮另授唯一main
文档租约，仅登记原Q-022，05仍v0.7，不改机器源或任何实现。

新增的 **独立源码实审事实** 来源 `t17-rereview-ab6713d/review.md`，目标精确
`ab6713def7cd9b39402470829104b7835196a97c`：T-17专属133、冻结适配37、指定强兼容350、
编码/分层42均通过且各退出0；新增邻界 **79 passed / 3 failed，退出1**，三失败归并为
**R1-P1**（失败终态重开后漏恢复并重复执行）及 **R2-P2**（已知失败重放被实时stale预检
改写）。该实审确认原即时缺陷多数已修复，F7整体终态/重放边界仍未关闭；原23/14及材料
静态核准的历史继续保留，不能称原字面37全绿、整体无阻塞、架构终审通过或T-17可合入。
新的恢复分类请求尚未获答，不将审计建议或请求方案登记为裁决，不改上述已批准内部契约；
仍须作者修复新SHA独立复审、强回归及Gemini终审后另行授权。本轮最终精确tip及其分支/
ff-only/main实际复验与唯一文档租约释放随交付，不替任何未审业务报完成。

**Q-022 有效终态补充（R1/R2，2026-11-28，追加于原历史之后）：** Gemini
`msg_4f260aa4ffce`（答 `msg_ff3c6b45a593`）已答复上一阶段待答的恢复分类及重放优先级。
以下是新增有效裁决，保留以上当时“未答”与实审失败历史；**不批准 ab6713d 源码、不授main
租约、不关闭R1/R2**，也不新增外部wire字段、事件类型、DB schema或05版本。

**R1：由引擎写入权威内部封套，恢复必须交叉核验。** 脱敏后的
`reason="[REDACTED]"` / `cards="[REDACTED]"` 仍可通过字符串校验，不能重新校验脱敏输入
反推失败；仅凭“无ActionRejected＋无action_requests”的通用ok=false也可能误分类。
在既有 `src/pkddz/engine/game.py` 的 `GameEngine.record_input_failure(call)` 内统一构造
下述封套，写入现有 `ToolCalled.payload.args: FrozenJson`，只用于内部持久事实：

| 封套字段 | 写入边界 |
|---|---|
| `failure_kind` | 固定 `"input_validation"`，由引擎构造，不由玩家声明 |
| `request_id` | 仅当 call.args中的ID为合法、安全、非空str且长度≤64时写原安全ID，否则写null |
| `input` | T-17提供的已脱敏safe_args副本，不含秘密原文；玩家参数全部嵌套在此，不平铺到分类顶层 |

顶层request_id继续兼容 `_event_owner`。正常 `GameEngine.submit()` 的 `_submission_tool`
只白名单写6个正常字段，绝不产生顶层failure_kind封套，玩家无法通过正常提交伪造分类。
以下分别是安全ID和缺ID的内部封套示例，不是新增工具参数或对外响应：

```json
{
  "failure_kind": "input_validation",
  "request_id": "r1-reason",
  "input": {
    "turn_id": 1,
    "request_id": "r1-reason",
    "cards": "3",
    "reason": "[REDACTED]"
  }
}
```

```json
{
  "failure_kind": "input_validation",
  "request_id": null,
  "input": {"turn_id": 1, "cards": "3", "emotion": "invalid"}
}
```

`tool_accounts.restore_input_failures` 重开恢复，仅在全部条件成立时恢复
`(event.payload.seat, request_id)` 为已确认输入失败终态：

1. 真实事件为ToolCalled，tool为submit_action，且 `event.payload.ok is False`。
2. args是上述引擎封套映射，failure_kind恰为input_validation，顶层request_id为合法安全
   非空str、长度≤64；不能用玩家平铺键或任意ok=false代替权威封套。
3. 交叉核验该 `(game_id, request_id)` 在action_requests不存在，state.events中亦无同ID的
   ActionPlayed或ActionRejected。若同ID的input_validation事实与上述任一持久动作/拒绝/
   缓存共存，属于矛盾持久状态，必须抛 **GameBoundaryError fail-closed**，不静默挑边。

无failure_kind的普通 `ToolCalled(submit_action, ok=false)` 绝不猜作参数失败；
`request_id is None` 的缺ID失败仍正常计入validate_remaining提交次数，但不进入逻辑ID
重放集。严禁重新对input跑 `SubmitActionArgs.model_validate` 反推失败，严禁恢复秘密原文
或重开COMMITTED；封套本身也不是外部wire、事件类型或DB schema扩展。

**R2：完成安全校验后的唯一重放优先级。** `tools.py` 的 `_preflight` 和
`PlayerToolBoundary.prepare` 对submit_action保持既有可信绑定及严格owner保护，依次为：

| 次序 | 唯一处理路径 |
|---|---|
| 1 安全身份校验 | 先校验结构性request_id不含敏感信息，否则安全拒绝，不入库、不计费 |
| 2 T-10业务持久缓存 | read_action_request命中后走engine.submit严格owner核验；本owner原结果加duplicate=True，错席NOT_YOUR_TURN；优先于过期/终局/暂停 |
| 3 本座已确认输入失败 | 本局 `(session.seat, request_id)` 命中已确认/已恢复_input_failures时，先于实时STALE_TURN/GAME_OVER/NOT_YOUR_TURN/SUSPENDED重放原固定失败 |
| 4 未缓存新请求 | 仅此时执行实时GAME_OVER → STALE_TURN → NOT_YOUR_TURN → SUSPENDED预检，拒绝新执行 |

第3步独立PlayerSession.dispatch抛已脱敏 **KnownInputFailureError**；T-20桥prepare返回原
Q-022固定内部ToolResult，response仍为 `ok=false/error=INVALID_TOOL_ARGUMENTS/message=参数无效`，
outcome=CallOutcome.PLAYER_FAILURE、accepted=False、terminal=False；**零新attempt、零新事件、
零二次扣费**。若ID属于其他座位的已知失败，只按跨席保护返回NOT_YOUR_TURN或拒绝，绝不
泄露他席失败信息。原同ID终态不重开，纠正使用新request_id，不改Q-015/Q-016/Q-018边界。

**必须保留的验证与范围：**

| 原反例/邻界 | 必须保留的期望 |
|---|---|
| R1原reason/cards秘密输入、脱敏后可过Schema | 保留原独立材料的reason="sk-IndependentRestoreReason"、cards="sk-IndependentRestoreCards"合成输入；真实重开后仍只重放失败，不二扣、不出牌，保留emotion非法枚举正对照 |
| 无failure_kind的普通ok=false、缺/非法ID | 通用失败不误猜；缺ID仅计次数不入重放集；安全非空≤64与null边界保留 |
| 封套同ID与ActionPlayed/ActionRejected/action_requests冲突 | 分别保留矛盾持久状态反例，GameBoundaryError fail-closed，不静默选响应 |
| 跨席猜失败ID | 不泄露已知失败结果，不削弱T-10业务缓存owner核验 |
| R2同进程及真实重开后turn_id=0、暂停、终局 | 原失败稳定重放、零新attempt/事件/二扣，新request_id可正常纠正 |

上述合成输入来源 `t17-rereview-ab6713d/review.md`，不以只剩非法emotion的较弱用例替换
reason/cards反例，也不改变已有失败断言来冒称原审已通过。

本补充仅在既有game.py及T-17自身 `src/pkddz/agents/tool_*.py`、tools.py与对应测试/报告
实现；原四个跨卡既有文件最小授权不扩大。不改base.py、agent_retry.py、BotDriver、budget.py、
events.py、state.py、store/*、任何__init__.py、05或机器Schema。修复后须提交新精确SHA，
由原独立复核者闭环上述反例和既有强回归，再报Gemini终审；本登记不等于源码批准或main许可。

## Q-023 [T-16 CLI] 06 §8 单行PLR0913例外

**状态：仅该单行lint例外已批准；T-16 CLI增量代码尚待独立复核及架构终审，无main许可。**
来源 Gemini `msg_6fe6c961a305`（答 `msg_fb1d42f6cc65`）。原答已只读确认当时cli.py没有
既有noqa，此项须为该文件唯一一条，严格遵循06 §8“每文件例外≤1、登记并经架构批准”。

唯一准许位置是 `src/pkddz/cli.py` 的 **def stats声明行**一处 `# noqa: PLR0913`，必须附
原理由：**Typer声明式CLI七选项，立即封装StatsRequest（Q-023）**。函数体必须立即将七个
声明选项封装为StatsRequest；其余所有业务/辅助函数仍须≤5参数。不能扩到别的函数/文件，
不能放宽pyproject.toml的ruff配置、增加依赖或改变06标准。本分支只登记例外，不抄写该代码。

本登记按架构要求在原Q-022本轮已合 `132283df1431b72c84b9c9b0eb488c67c9fe62d1` 且释放
租约后另任务串行追加，T-16作者不写中央文档。补齐16根导出及真实一致性只读CLI的新精确
SHA仍须定向独立增量复核及架构终审，单行例外批准不替代这些门槛，也不是main合入许可。
本轮仅分支准备；派工时T-24持唯一main租约，未收到其实际完成回执不登记已合，T-17仍在
修R1/R2、T-16 CLI仍待独立增量审，不据此报M4/M5完成。

**Q-022终态补充/Q-023原审通过与本轮合入事实（2026-11-28，保留以上准备阶段原文）：**
协调者完整核对原审 `5914875e0aa5379b5463dc172836d52ba1eba7f8` 相对
`132283df1431b72c84b9c9b0eb488c67c9fe62d1` 的两文件diff及两份Gemini原答，文档无阻塞；
来源 `q022-terminal-q023-coordinator-review.md`、`check-q022-terminal-q023-doc.py`，轻量
检查退出0。原审2564默认测试及四项仍是文档作者实跑，不冒称协调者或Gemini亲跑代码。
本轮正式确认T-24已合 `9136fd87c7a9916eaabdcfa12dd9e90b354cfe74`、T-28已合
`8b6c04e83fe275cbfe7a2641f3a4c496b82479b4` 并各自明确释放租约；对应来源为
`docs/reports/t24.md`、`docs/reports/t28.md`及PROGRESS第41/42行。此前“未获T24完成回执”
属于准备阶段历史，当前另授唯一main文档租约，仅落已审Q-022补充与Q-023。

以下仅为**独立实审状态更新，不是新增架构裁决或代码合入批准**：

- `t17-rereview-c146e20/review.md` 精确目标
  `c146e203e310e7c85026c5afd0ca192d1ae0c339`：独立179/冻结37/原样82/强兼容350/静态42
  均通过、各退出0，原R1/R2已闭环关闭；新51项规范封套恢复邻界为 **46 passed / 5 failed，
  退出1**，归一项 **C1-P2恢复形状校验缺口**，仍阻塞整卡。其为非规范持久映射被恢复为
  可信失败的合成反证，不声称已证明玩家可伪造引擎封套，也不把R1/R2重新记为未修复。
  协调者现限定原作者修复C1，仍待新SHA独立复核与架构终审，不报T-17整卡批准。
- `t16-cli-review-10c1488/review.md` 精确目标
  `10c14881aa5ad4642af32ac64bfc33e11ffc6ae8`：增量审仍有 **1项P2**，合法比较赛道名字面
  字符串 `"null"` 与未指定比较赛道的None在CSV/Markdown输出中无法区分；真实原生run及六条
  stats命令均退出0，但无损区分断言退出1，待作者修复及新SHA复核。Q-023单行例外已批准
  不代表该增量终审或main许可，不能把旧核心通过泛化为此边界通过。

上述审计发现和作者限定修复派工不新增外部规范、不扩大既有授权文件范围；原Q-022封套/
重放优先级及Q-023唯一stats PLR0913例外逐字保留，05/06/机器Schema不变。本轮不纳入
T-17/T-16未合代码，不报M3/M4/M5完成；最终精确文档tip的分支/ff-only/main四项、文档/
gen:types只读检查及唯一租约释放在完成后随交付记录。

## Q-024 [T-21/T-20] Gemini 签名响应遇标准历史裁剪的内部受限支持

**状态：架构支持边界已批准，精确补充为最终唯一有效边界；T-21 尚须独立预审和架构终审，
本登记不批准其未提交源码、不表示完成或可合入，也不授 main 租约。**

两答日期均为 **2026-11-28（Asia/Shanghai）**，已核对来源消息、回复关系与完整归档：

- 原裁决 Gemini `msg_2da97efc6dae`（答 `msg_7583404338d7`，23:06:10），归档
  `/Users/lefthand/.orca/bots/bot/gemini-q024-signature-ruling.md`。
- 精确补充 Gemini `msg_60e74110847c`（答 `msg_f977c818cebc`，23:09:02），归档
  `/Users/lefthand/.orca/bots/bot/gemini-q024-signature-addendum.md`。

**提出背景与裁决覆盖关系：** 已合 T-20 `BaseAgent._discard_unexecuted` 在已接受提交或
终态关闭回合后，合法清空待执行工具并从模型历史删除这些调用，避免留下无结果的调用。
原申请反例为同一响应中已接受的 `submit_action(a)` 后还有带签名、未执行的
`get_rules(b)`；原答允许明确受限的 fail-closed 交付。随后补充覆盖“保留首部 a 的签名，
但未签名尾部 b 被裁”的第二反例，统一收紧同一安全限制。**以下仅按补充执行，不能把
首签名仍在等同于裁剪后的原生工具组仍完整，也不保留较窄原规则作为并行现行规则。**

**唯一有效支持边界：** 任意 Gemini 原生响应的任意 Part 存在 `thoughtSignature`
（包括首/尾 `functionCall` 及 `thought`/`text` Part），且 T-20 合法裁剪该响应中的
任意未执行工具调用，则下一次 HTTP 前必须 fail-closed 抛 `SDKError`：**零新 HTTP、
零丢弃或迁移签名、零虚构 `functionResponse`、零回合关闭后越权执行**。未裁剪的单调用
及完整执行的并行工具组，继续按完整原生 Part 原样无损续聊，包括首调用签名与思考/
文本签名。禁止用 `skip_thought_signature_validator`、禁用思考、强改单工具协议或
自动重试规避这一边界。

**协议资料与服务实测分列：**

- Enterprise Agent Platform 官方 [GenerateContent 思考签名指南](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/thinking/thought-signatures)
  要求签名随原 Part 原样回传；手工处理并行工具组时保留全部调用，随后同序返回全部
  对应结果，不交错调用与结果。该指南约束支持上述保守限制，不构成 Developer 服务实测。
- `vertexai=False` 的 Developer API 实际服务端行为尚未实测；锁内
  `google-genai 3.6.1` 的离线结构支持也不证明 Developer 端允许部分工具组。
  不把 Enterprise 指南、离线官方 SDK 接受或作者开发自测冒称为该服务已验证。

**T-21 报告与独立预审的双反例必验门槛：** 两例均须使用真实
`BaseAgent + PlayerToolBoundary + SQLite`，由合法已接受的 `submit_action(a)` 关闭
回合，使同响应尾部 `get_rules(b)` 未执行并被 T-20 裁剪：

| 反例 | 原生签名位置 | 下一轮必须验证 |
|---|---|---|
| 1 | 被裁尾部 b 自带 `thoughtSignature` | 新 HTTP 前 `SDKError`，`requests == 1` |
| 2 | 保留首部 a 带 `thoughtSignature`，被裁尾部 b 未签名 | 新 HTTP 前 `SDKError`，`requests == 1` |

本登记只冻结必验要求，**不宣称这两例已独立通过**。T-21 报告须诚实列为 **T-20 标准
历史裁剪与 Gemini 原生签名续聊之间的已知跨层受限边界**，不能推为调用方/用户责任，
不能宣称被裁签名工具组已覆盖整局无损续聊。

**分阶段处理与文件边界：** 阶段 1，T-21 按准确受限支持完成离线官方 SDK 交付、独立
预审（含官方协议约束核对）及架构终审；阶段 2，仅当后续 T-23 真实模型联调确需支持
完整原生含签名尾部时，另开跨层设计审查。本轮无真实模型、凭据或费用授权，不改已合
T-20 的 `base.py`、`agent_types.py` 等文件，不改 05 版本/内容、06、机器 Schema 或
外部 wire，不授任何业务 main 许可。中央仅在本文件末尾追加内部登记；审查报告与证据
置于 `/tmp/central-q024-prepare/`，不写 tracked 报告或 PROGRESS。以后正式合入仍限本
单文件，最终进度由 Orca 事项记录，不据本裁决扩大范围或替代 T-21 代码验收。

## Q-025 [Stage/Show] 覆盖发布代次、同代事实刷新与完整覆盖重编译

**状态：第一阶段 F1 + G2 仅获独立分支实现授权，尚未代码终审或合入；不授 main 租约。**
唯一来源 Gemini 响应 `msg_a0c2b8b615f1`（答请求 `msg_67b1a9ea8dad`），
时间 **2026-11-28T19:26:14Z（Asia/Shanghai 为 2026-11-29）**，完整归档
`/Users/lefthand/.orca/bots/bot/gemini-stage-refresh-overrides-ruling.md`。
以下为内部契约登记，不表示相关实现已完成或通过验收。

**F1：`Timeline.rev` 仅表示覆盖发布代次。** `rev=1` 是无覆盖文件的基础编译；
每次成功发布完整覆盖文件产生 `rev=base_rev+1`。实时事件允许同 `(game_id, rev)`
追加为单调增长的新不可变事实前缀，不因事件追加递增 rev。舞台须原地刷新当前同 pair：
以 clips 中最大 `event_seq` 为 `maxEventSeq`（空集为 -1），拒绝更低水位的旧回包，
相同水位且结构相同的内容为 no-op；bridge 缓存和 StageSync 均须防回滚、去重。
刷新不重置时钟、不进入 loading、不新增 ready、不改变播放/暂停状态，仅按当前时钟重绘。
选局和选 rev 仍由 WS 独占，`postMessage` 不能切局或切 rev；既有安全校验保持，
WS / `postMessage` 协议形状零改变，不升 `05-interfaces.md` 版本。

**G2：公开 `show.apply_overrides(..., *, expected_base_rev: int = 1)` 完整覆盖多代契约。**
严格要求 `type(expected_base_rev) is int` 且值 >= 1，拒绝 bool、0、负数及其他无效类型；
`overrides.base_rev` 必须与之匹配，无效值或版本不匹配均抛 `TimelineError`。版本校验与原始 events 的
targets 校验均须在调用 TTSProvider 前完成。默认仍拒绝 `base_rev=2`；显式传入
`expected_base_rev=2` 才可将 `base_rev=2` 完整编译为 `rev=3`。每代始终从不可变原始
events 和本次完整 overrides 重编译，编译 rev 为 `overrides.base_rev+1`，不叠加已覆盖
Timeline、不私改顶层 rev。T-24 现有锁内冲突检查、CAS/版本核验和原子发布本阶段无需修改。

**授权与后续边界：** 第一阶段仍须独立复验与 Gemini 代码终审后另行批准合入；
第二阶段 G1 生产装配与 G3 动态媒体注册尚未授权编码，不将后续方向登记为已实现规范。
本次中央仅在本文件末尾追加内部 Q 号，不改 05/06、机器 Schema、PROGRESS 或业务文件；
登记本身不批准实现、不授 main 租约，也不宣称 M5 完成。

## Q-026 [Engine/Runtime] 有限提交后通知、既有库重启与暂停所有权

**状态：B1 已独立复核、架构终审并合入 main `34f95242c3f8665f93038ab69f14e8fa27a12b2f`；本 Q 仅登记内部工程契约，B2/C 未授权实现。**

**架构来源与覆盖关系：** Gemini 原裁定 `msg_5aa961682e7b`（答 `msg_c14e775c199e`，2026-11-28T22:09:49Z）、补充 `msg_a2ef1bb36e65`（答 `msg_4605a5b07127`，2026-11-28T22:15:22Z）及最终裁定 `msg_b33addd1fc22`（答 `msg_b2aea0bb9a66`，2026-11-28T23:28:00Z），三者 Asia/Shanghai 日期均为 **2026-11-29**。完整原文依次归档于 `/Users/lefthand/.orca/bots/bot/gemini-phase2-b1-ruling.md`、`gemini-phase2-b1-supplement-ruling.md`、`gemini-phase2-b1-final-ruling.md`。以下以最终裁定第 3 节为唯一精确边界；补充已取代原业务入口直接等待 shield 及既有库五行 exists 方案，冲突旧句不作为并行现行规则。

**1. `GameEngine.after_commit` 有限同 loop 通知。** SQL 事务真正提交后，在引擎锁内同步入队并启动单实例串行通知 task，零 `await` 间隙；rollback、幂等无写不通知。业务写方法返回已提交结果，不持锁等待回调。调用方退出全部工具/engine 锁后可显式 `drain_notifications()`，由 `asyncio.shield` 保护在途任务。回调普通非取消 `Exception` 仅记日志，不回滚 SQLite、不回退状态、不重跑业务，并继续后续队列；回调自身主动 `CancelledError` 终止当前排空，余下已入队通知由后续提交或导演重连经 `EventJournal` 补齐。

SQLite 与 WS 不构成跨资源原子事务，无 store outbox，不承诺进程崩溃永送达。调用 `RuntimeRegistry.close()` 前，调用方须先停止持续写者并排干已准入入口，包含先前交出的 runtime/session/engine 引用，再收尾有限已提交通知；不宣称任意仍写入下的原子停机。

**2. 既有库与重启 fail-closed。** `open_existing_track_database` 仅以 `mode=rw` 附着当前 `SCHEMA_VERSION` 且核心表 `games`/`events`/`action_requests`/`llm_calls` 完整的既有库，不新建、不静默迁移；保留安全 PRAGMA 与真实文件身份绑定。运行期持有 `runner_lease`，跨进程约束协作的 pkddz 运行时，不宣称拦住外部手工 sqlite。冷附着时，启动前已 `SUSPENDED` 且无本活体运行时暂停所有权，或中段/已有当回合 `llm_calls` 审计的遗留回合，一律 `GameBoundaryError`/409 拒绝重建或恢复，不造第二引擎/预算或假恢复。

**3. 暂停所有权：已实现与冻结方向分列。**

- **B1 已实现并合入上述 main：** 空闲/外部工具回合由 `GameRuntime` 在 control 串行及 `PlayerTools` 锁内，先冻结预算再持久 `TurnSuspended(cause="manual")`，登记 `manual_suspension_seq`。恢复严格核对该 seq，先持久 `TurnResumed` 再恢复同一账户预算；终局及外来无主暂停拒绝。
- **B2 仅冻结设计，尚未另授实现：** 在途 `BaseAgent` 驱动由上层 `control_lock` 设 `manual_hold`，cancel 并 await 驱动 Task 收尾，不持工具锁等待；复用既有 `BaseAgent._run_guarded` → `RetryRunner.pause` 与 `PlayerToolBoundary._suspension_seq` 暂停所有权。人工恢复经公开 `BaseAgent.resume()`，允许显式恢复 `ProviderSuspended`，未解 `PricingError`/`UnsafeToolInputError` 仍 fail-closed 拒绝。`agents/*` 继续冻结，此方向尚未接线或验收。

**串行次序与范围：** B1 已合入并明确释放租约 → 中央单一写者单文件登记 Q-026、另经核对合入并释放 → 再请求 B2 精确启动裁定；B2/C 仍须另请精确裁定，不由本登记授权。本轮仅独立分支准备，不授 main 租约；不升 05 版本，不改 05/06、Schema/wire、业务、配置、锁或 PROGRESS，不外推 M4/M5、live、真实模型或付费。

## Q-027 [Serve/Runtime] 原生 exec 例外、未知预算与暂停时钟分域

**状态：阶段 2C 已完成独立复核、架构终审及实际 ff-only 合入，当前 main 为 `cc15a68b280845a2673009e04afcb92a77c9a63a`，唯一 main/报告/PROGRESS 租约已明确释放；本轮仅独立分支登记准备，不授 main 租约。**

**架构来源与日期：** 以下三份完整裁定的 Asia/Shanghai 日期均为 **2026-11-29**：

- 精确补充 Gemini `msg_65a4687e0121`（答 `msg_8581566db323`，2026-11-29T01:48:02Z），归档 `/Users/lefthand/.orca/bots/bot/gemini-phase2-c-second-supplement-ruling.md`。
- 时钟补充 Gemini `msg_d0f86d28db39`（答 `msg_ebad3fbbbc30`，2026-11-29T02:03:33Z），归档 `/Users/lefthand/.orca/bots/bot/gemini-phase2-c-clock-supplement-ruling.md`。
- 整卡终审 Gemini `msg_21dec6eb4e5b`（答 `msg_760cd66d5304`，2026-11-29T02:56:36Z），批准精确代码 `4f6b7334fbdef8177a05e72ea7eb5b4c11ba8678`，归档 `/Users/lefthand/.orca/bots/bot/gemini-phase2-c-final-ruling.md`。

**1. 唯一原生 exec 单行 S606 例外。** 仅批准 `src/pkddz/_serve_cli.py` 中唯一的
`os.execv(sys.executable, arguments)` 调用行，并保留具名理由
`# noqa: S606 固定解释器，无shell/凭证（Q-027）`。解释器固定为 `sys.executable`，
不经过 shell；凭证来源仅通过显式 manifest/token 文件路径或环境变量名引用，
凭证明文绝不进入 argv、URL 或日志。此例外不扩至任何其他调用、函数或文件，
不新增其他位置的 `noqa`，不放宽 Ruff `S` 规则或 06 标准，不用反射规避检查。

**2. 未知预算仅显式 opt-in。** `build_referee_view` 的 keyword-only 参数及
`RefereeSnapshot` 末尾字段均为 `allow_unknown_budget: bool = False`，保持既有调用兼容；
默认仍在已有回合且 `budget is None` 时抛 `ObservationError`，保留 T-12/T-24 拒绝边界。
仅显式传入 `allow_unknown_budget=True` 且无真实预算时诚实输出 `budget: null`，
不以 `state.turn.payload.budget` 或其他历史初始值伪造当前余额，其余裁判字段保持完整。
`referee_store.referee_view` 仅转发该字段；`ServeRuntime.snapshot` 仅查询公开
`registry.active_budget(game_id)`：已附着活动回合提供真实剩余预算并保持该字段为 False，
未附着历史终局、预重启 `SUSPENDED` 或其他未附着局显式置 True 并返回 null。
只读 `GET /referee/games/{id}` 绝不因此调用 `registry.game(gid)` 或新建、附着账户。

**3. 暂停时钟工程注记。** `GameRuntime` 按每局已提交暂停/恢复事实累计暂停偏移，
暂停期间（含 `TurnResumed`）的 `game_clock_ms` 保持暂停点，恢复后扣除累计暂停时长
并单调推进；`TurnBudget` 与 `deadline_ms = raw_now + budget.time_left_ms` 继续使用
真实原始单调时钟，与演出投影分域，不冻结全局时钟、不用演出时钟计算预算。

本登记仅记录以上已批准内部边界，不修改 05/06、Schema/wire、源码、根导出、规则、锁、
既有报告或 PROGRESS，不外推其他豁免、后卡权限或 M4/M5 完成；正式文档合入仍待协调者
审阅本轮精确补丁后另授唯一 main 文档租约。
