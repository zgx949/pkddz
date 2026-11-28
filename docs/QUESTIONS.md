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
