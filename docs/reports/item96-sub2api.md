# Item96：sub2api 三家选手候选

本候选在独立分支 `zgx949/sub2api-model-roster` 实施。工作树先从旧
`371ad60381352d4c43ae369761ec88e1284ac9bc` 正常 fast-forward 到精确批准基线
`4feb9ba0d2fe9b3b754f0faa1a980c500386971f`，基线 tree 为
`cc445a00e88e46898bb4378b22286ee1dadde980`；实施前工作树干净。
无 AGENTS.md；遵循 `docs/06-coding-standards.md`。

## 真实协议证据与边界

先用每家自己的凭据各读一次模型列表：Codex/Claude `/v1/models`、Gemini
`/v1beta/models` 均为 HTTP 200。随后执行已批准的 **6 次 POST，总额已用尽**，
各家一个型号、一次 `get_bid_rules` 查询及一次工具结果续聊；没有 SDK 重试。
这证明短工具往返，不代表真实整局或完整 `submit_bid` 实盘验证。

| 选手 | 固定型号 | 实证协议 | 两次状态 | 原始 usage 摘要 |
|---|---|---|---|---|
| openai | gpt-6-luna | `/v1/responses` | 200 / 200，completed | input/output 4434/15、4471/21；cache creation 4431、4468 |
| claude | claude-haiku-5-5 | `/v1/messages` | 200 / 200，tool_use → end_turn | input/cache creation/cache read/output 27/1695/0/90、279/0/0/12 |
| gemini | gemini-3.1-flash-lite-preview | `/v1beta/models/{model}:generateContent` | 200 / 200，STOP | prompt/candidates/total 7783/12/7795、7752/1/7753；thoughts/cache 省略 |

只向已批准的 HTTPS origin 发送。关闭 ambient proxy、redirect，响应有体积/时间
上界；没有上游异常或原始 header/body 日志。脱敏摘要位于本机临时文件
`/tmp/pkddz-item96-probe-summary.json`；没有保存凭据文件、请求 header 或原始 body。
此后所有验证都使用合成凭据、MockTransport、临时数据库/账本/归档和本地音频。
未启动或操作 8427，未读其它生产 .env、未改生产账本。

技术资料仅使用以下主源，已浏览核实：

- [sub2api 官方路由](https://github.com/Wei-Shaw/sub2api/blob/main/backend/internal/server/routes/gateway.go)
- [sub2api 官方端点定义](https://github.com/Wei-Shaw/sub2api/blob/main/backend/internal/handler/endpoint.go)
- [OpenAI Responses](https://developers.openai.com/api/reference/resources/responses/methods/create/)
- [Claude 工具协议](https://platform.claude.com/docs/en/agents-and-tools/tool-use/overview)
- [Gemini 工具协议](https://aistudio.google.com/docs/function-calling)

## 配置与凭据

可信 serve 清单只需在现有 `arena` 下显式增加：

```yaml
arena:
  gateway:
    env_file: /path/to/private/credentials-file
```

该文件使用现有 `NAME=VALUE` 文本格式，变量名只有：

```text
SUB2API_BASE_URL
SUB2API_CODEX_API_KEY
SUB2API_CLAUDE_API_KEY
SUB2API_GEMINI_API_KEY
```

不提供或复制任何 Key。base URL 的允许值固定为批准网关 origin；路径、userinfo、
query、fragment、HTTP 或其它 host 均不能成为目标。文件须为 NOFOLLOW、0600、
常规单链接，父目录 0700；不执行 dotenv，不发布网关 key 到进程环境。
缺少某家 key 时该选手不列入 `configured_players`，页面选项禁用。
没有 gateway 清单时不读取该文件，原默认 DeepSeek/Bot 入口保持可用。

凭据在实例内使用 SecretStr、exclude/repr 保护。配置不可包含明文 key 字段，
HTTP/API、前端生成物和日志都不接收凭据配置。每家的不同 key 只绑定该家的
精确协议路径。认证错误为固定分类，成功响应回显 key 则拒绝执行并脱敏保存。

## 协议、工厂与隔离

- `agents/gateway_profile.py`、`gateway_http.py`：显式私有目标、两段原发送门、
  一次 complete 一个原生 HTTP，无代理、重定向、自动工具或自动重试。
- `agents/responses_agent.py` / `responses_messages.py`：独立 Responses 叶模块，
  平铺 function、function_call_output、原生推理条目和调用关联，store=false。
- `agents/gateway_native.py`：继承既有 Messages/GenerateContent 的响应验证、
  signed block/Part、native call ID 和同席历史。只替换显式网关传输。
  本机 google-genai 源码会无条件读取 GOOGLE/GEMINI ambient key，所以网关使用
  受 SDKHTTP 保护的原生 HTTP；审计 raw 显式标注 `_gateway.transport=native_http`
  和 `protocol_path`，不伪称官方 SDK 发出的请求。
- 原官方 OpenAI ChatCompletions、Anthropic Messages、Gemini GenerateContent
  默认 target、profile 和严格 usage 解析保留；官方工厂提前拒绝网关 key。
- `gateway_tools.py` 只机械包装既有输入 schema；三家分别支持 bid-v1/play-v1。
  SDKSession 固定局/席/参数/schema，不允许工具或身份切换。
- `server/gateway_provider.py`、`arena_provider.py`、`showmatch_provider.py`：同一
  BaseAgent/工具运行时/审计链；每局、每席、每阶段独立实例。
  happy-call-rob 出牌使用锁定的 engine_to_physical，物理人设随身份转动。
- `arena_show.py` 新增三家 display_name；happy-call-rob 沿用 roster 的同名标识。
  前端通过现有 exact alias 匹配五张立绘，character 和旧展示事实保持原值，
  canonical Timeline 不漂移；不改素材、人设或声音。reason/OS 不进入对手上下文。
- 导演 95 仍只读合并 sidecar/SQLite；真实请求、响应、工具、usage 和物理席
  可追溯。出牌同时标记 engine_seat 与 physical_seat。长正文沿用原有安全
  截断限制，已隐藏的工具声明明确显示“工具声明已隐藏”，完整审计仍持久保存。

## 冻结费用语义与逐字段传播

三家价格 **未知**；未引用或推定官方价格，也没有套用 DeepSeek 费率。

| 层 / 类型 | 新语义 | 原路径保护 |
|---|---|---|
| `agent_cost.Unpriced` | 精确 reason=`unpriced_gateway` 的显式标记 | 不是 TokenPrice(0)，None 仍非法 |
| `SDKConfig.price` | TokenPrice 或显式网关 Unpriced | 无 gateway 的 Unpriced 被拒绝 |
| `SDKSession` | 保留实际 usage/native raw，不累加虚假 cost；预算 on 网络前拒绝 | 原定价、尝试上限、签名/工具固定校验不变 |
| `AuditConfig` / `CallAudit` | 真实 input/output 计数；accounting.complete=false、exact_cost_usd=null、usd_per_million=null、reason | 原 TokenPrice 的精确计算不变 |
| `LlmCall` | 原表结构不变；兼容 cost_usd 标量仍为 0，但附完整未知 accounting | 不把该兼容列当实际费用 |
| `store.showmatch_audit` | 仅精确 reason 接受新严格分支；实际 usage 须与列逐值相等 | 其它 reason、伪 priced、bool/矛盾计数仍拒绝；原严格分支保留 |
| `ArenaLedger._Game.unpriced_attempts` | attempt → model ID，在 HTTP 前持久化，默认空 | 独立于 91 reservations/conservative/blocked；不改金额或伪造有限预留 |
| `ArenaLedger._Game.spent` / committed | 只累计已知真实金额，混排 DeepSeek 金额保留 | 不执行 None + Decimal，也不以未知替换已知累计 |
| `ArenaLedger.spent` / game()[1] | 含未定价证据的总计/本局为 None | 已知部分仍在账本、committed 与逐次审计中可核对 |
| ArenaStatus / ShowmatchLive | cost_usd/spent_usd 沿用 nullable 字段，显示未知；configured_players 只公开类型名 | 无 host/路径/凭据公开配置 |
| 导演 call_entry | cost=null，实际 token 列保留；坏/缺失 usage 仍显示未知 token | 原 accounting.complete=false 的旧未知 usage 行仍按旧规则处理 |
| store 审计导出 / stats RecordedUsage | 仅遇 unpriced reason 时可见费用为 null | 保留旧记录的账面统计语义，避免新兼容零值冒充真实零费用 |

预算语义采用协调者/Gemini 冻结的 A：无在途调用时，POST budget enabled=true
**200 成功并持久保存 true**；有 unpriced 证据时 spending_blocked=true、spent=null，
后续 DeepSeek 和网关付费准入均拒绝。本地 Bot 仍可用。
存在在途无限额调用时沿用 91 B1 冲突拒绝，状态仍诚实显示 off。
明确关闭预算后可继续混排测试，但证据和已知支出不抹除。
普通 reconcile 没有可信金额上界，不能把未定价记录按零或有限 reserve 清掉；
UI 明确解释未知锁，不显示“核销后已解封”的虚假承诺。未增加自动换账本能力。
若关闭保护期间的已知部分已超过旧上限，含 unpriced 证据时仍按 A 保存 on 并
严格封锁，既不提高上限也不抹去实际支出；重启保持相同封锁。没有 unpriced 的
原 91 金额校验保持原样，不能借此为普通 DeepSeek 调用绕过上界。

## 保护路径与生成来源

以下路径相对批准基线零差异：`docs/schemas/wire-v0.6.schema.json`、`src/pkddz/core/`、
`src/pkddz/engine/`、`src/pkddz/tts/`、既有工具参数/结果 schema 导出、DeepSeek
适配器、personas、BGM2MP3、12 个内联竞叫 WAV、现成五张立绘素材。
Timeline/Clip、引擎/竞叫事件、玩家工具输入输出及观众 OS 隔离均无 schema 修改。
不写 main、PROGRESS、生产 .env 或账本。

生成来源为后端 `arena_config.SeatKind` / `showmatch_models.ShowmatchLive` →
`web/scripts/export_contracts.py` / `showmatch_contracts.py` → 原 `npm run gen:types`。
生成差异限于 `ShowmatchSeatKind` 追加三家、ShowmatchLive 可选 configured_players
以及样本的默认空列表。没有手改生成物。

## 验证记录

所有运行资源均为本工作树专属 fixture/临时目录。Python 全量回归 6225 通过、
65 个原 live/slow/perf 用例按既有标记排除；最后增补的 5 项缺字段/529 反例由
68 项守卫/存储/编码边界专项覆盖通过。ruff check、ruff format --check、mypy
均通过，既有 SDK/导演/Seed3/原 canonical Timeline 专项 58 项通过。

- 六次短真实工具往返完成后没有再调用上游；没有真实整局或实际 submit_bid 实盘。
- 三协议 × 两 profile MockTransport，工具结果续聊、签名/推理元数据、401 回显、
  网络超时/取消、未知 usage、错误 origin、最终发送门、重定向、无 ambient key。
- 完整离线 happy-call-rob 三模型对局，物理地主 1/2，三家叫抢/出牌/查询工具、
  物理人设、对手 OS 隔离、导演双阶段和只读费用均覆盖。
- 经典混排 DeepSeek/Claude/Gemini，已知成本累计与未知汇总；API 200 开启预算、
  重启持久保护、两类付费拒绝、明确 off 后继续、普通核销不能清证据、91 B1
  在途拒绝和持久化失败前不发送。
- 前端完整回归：114 文件 / 1138 测试通过；build、typecheck、gen:types --check
  及旧 showmatch-compatibility 通过。
- Orca 浏览器在独占本地 fixture 端口检查两套选席和五张立绘、导演输入/输出/
  submit_bid/未知费用；预算 on 时两套开始按钮禁用并有中文原因。
  五图加载成功，3 条合成监控记录，console 无错误，外部资源请求为 0。
  脱敏截图留在本机 `/tmp/pkddz-item96-roster.png`，不包含私有配置或凭据。

候选 SHA/tree 由最终交付消息给出，待协调者独立只读复核；本报告不申请或占用
main/8427 写窗口。

## 候选逐路径清单

- `docs/reports/item96-sub2api.md`
- `src/pkddz/agents/__init__.py`
- `src/pkddz/agents/agent_cost.py`
- `src/pkddz/agents/agent_logging.py`
- `src/pkddz/agents/agent_messages.py`
- `src/pkddz/agents/anthropic_agent.py`
- `src/pkddz/agents/gateway_factory.py`
- `src/pkddz/agents/gateway_http.py`
- `src/pkddz/agents/gateway_native.py`
- `src/pkddz/agents/gateway_profile.py`
- `src/pkddz/agents/gateway_tools.py`
- `src/pkddz/agents/gateway_usage.py`
- `src/pkddz/agents/gemini_agent.py`
- `src/pkddz/agents/responses_agent.py`
- `src/pkddz/agents/responses_messages.py`
- `src/pkddz/agents/sdk.py`
- `src/pkddz/agents/sdk_config.py`
- `src/pkddz/agents/sdk_profiles.py`
- `src/pkddz/agents/sdk_session.py`
- `src/pkddz/server/agent_log_view.py`
- `src/pkddz/server/agent_logs.py`
- `src/pkddz/server/arena_api.py`
- `src/pkddz/server/arena_config.py`
- `src/pkddz/server/arena_cost.py`
- `src/pkddz/server/arena_provider.py`
- `src/pkddz/server/arena_session.py`
- `src/pkddz/server/arena_show.py`
- `src/pkddz/server/arena_status.py`
- `src/pkddz/server/gateway_config.py`
- `src/pkddz/server/gateway_provider.py`
- `src/pkddz/server/roster_admission.py`
- `src/pkddz/server/showmatch_assembly.py`
- `src/pkddz/server/showmatch_models.py`
- `src/pkddz/server/showmatch_provider.py`
- `src/pkddz/server/showmatch_session.py`
- `src/pkddz/server/showmatch_source.py`
- `src/pkddz/stats/_metrics.py`
- `src/pkddz/stats/_models.py`
- `src/pkddz/store/audit.py`
- `src/pkddz/store/dialogue_redact.py`
- `src/pkddz/store/showmatch_audit.py`
- `tests/agents/gateway_support.py`
- `tests/agents/sdk_import_probe.py`
- `tests/agents/test_gateway_adapters.py`
- `tests/agents/test_gateway_guards.py`
- `tests/agents/test_sdk_facade.py`
- `tests/server/gateway_support.py`
- `tests/server/test_gateway_budget.py`
- `tests/server/test_gateway_config.py`
- `tests/server/test_gateway_roster.py`
- `tests/store/test_gateway_accounting.py`
- `web/src/arena/SessionInfo.tsx`
- `web/src/arena/SetupControls.tsx`
- `web/src/arena/SpendingLock.tsx`
- `web/src/arena/decode.ts`
- `web/src/arena/fixtures/roster.html`
- `web/src/arena/fixtures/roster.tsx`
- `web/src/arena/roster.test.tsx`
- `web/src/arena/roster.ts`
- `web/src/arena/showmatch/ShowmatchControls.tsx`
- `web/src/arena/showmatch/ShowmatchInfo.tsx`
- `web/src/arena/types.ts`
- `web/src/director/AgentLogEntry.tsx`
- `web/src/director/agent-logs.ts`
- `web/src/shared/contract-samples.ts`
- `web/src/shared/contracts.schema.json`
- `web/src/shared/types.ts`

## dc772250 独审后的最小追加修复（task_a55d5b857127）

修复父提交为 `dc7722501bcb639fba64fc7dfa55831bf163bb76`，其 tree 为
`2cbb4d63a6acdffc9987c66f0b0fcea6647033fa`；开始时原作者分支 clean。
本轮普通追加提交，不 reset/amend，不吸收浮动 main。本报告此前内容保留为原前缀。

原独审材料在 `/tmp/pkddz-item96-review-task036405e7`，报告、receipt、三份
脚本及日志未改。先以原脚本的字节一致副本，在原精确提交复现：协议矩阵
94 绿 / 9 红，导演坏 usage 3 红；追加 17 个对照全部通过。
自身复现与后续脱敏证据放在 `/tmp/pkddz-item96-fix-a55d5b`，不包含凭据文件。
该目录的 `original-hashes.json` 保存全部原材料 SHA-256，最终保护收据再核对。

### F1：普通异常和真实取消

- 新增网关专属 `gateway_io.py`，普通本地异常进入固定公开错误边界；离开
  except 后再抛出，并清除 cause/context，底层异常正文不进入公开错误或日志。
  保持两段发送门拒绝、可信实际网络故障、固定 HTTP 状态分类；不新增重试。
- 原始响应迭代在可取消的独立等待中执行。真实 task.cancel 后，即使流 finally
  或 close 抛 RuntimeError/ReadTimeout，调用仍以 CancelledError 结束；清理失败
  不返回可执行工具。被 finally 覆盖的取消、KeyboardInterrupt/SystemExit 也不吞掉。
- 每次显式关闭最多等待 1 秒，取消排干再最多 1 秒；关闭幂等。原始迭代取消
  排干最多 1 秒，迭代器和原流分别有上述关闭上界。若操作仍未排干，此绑定隔离，
  后续 complete 在任何新 HTTP 前拒绝；迟到异常由有限观察者取走，不向事件循环
  日志回显。不会自动重试、重建绑定或把清理失败解释为工具成功。
- `gateway_io.py` 唯一 BLE001 行内例外用于执行本次明确要求的“所有本地普通
  异常”脱密边界；没有放宽共享 SDK 或其它异常处理。系统信号不被当普通错误吞掉。

### F2：捕获与 JSON 前的真实流限额

- 新增网关专属 `gateway_stream.py`，只在显式网关 protect 时包装已有 transport
  的 inner，仍处于原两段发送门之内。共享 `sdk_capture.py`、`sdk_transport.py`、
  官方默认适配器和默认 HTTP 行为保持原 blob。
- 固定每个响应 **1,048,576 字节（1 MiB）**上限，覆盖短工具调用及签名/usage
  信封所需空间。累计实际 chunk 字节，超过上限的 chunk 不交付任意 response
  hook、无界 capture.aread 或 JSON；不信任 Content-Length。达到上限仍可成功。
- 仅网关请求协商 `Accept-Encoding: identity`，拒绝未协商压缩，避免解压扩大绕过
  字节限额。对测试/自定义 transport 已缓冲的响应另行做同一上限检查；真实流仍
  在读取过程中执行限额，不是只在缓冲之后检查。
- 超限/压缩拒绝返回无工具、无 usage 的无效响应；异常流或关闭失败则固定安全
  错误，均不执行工具。普通关闭与取消也覆盖超限路径。

### F3：导演仅恢复可靠 token

- 仅精确 `reason=unpriced_gateway` 分支清空兼容 SQL 费用标量并谨慎恢复计数。
  复用公开 canonical `showmatch_audit.validate_audit_call`，忽略数据库分配的 id，
  要求完整未定价见证、严格非 bool 整数 usage、缓存范围及 SQL 列一致，且验证
  副本与原记录一致，才显示真实 input/output token。
- 空/缺失/bool/浮点/负数/矛盾/cache 越界或伪 priced 数据一律 token=null、
  cost=null；合法 SQL 持久 id、bid/play 和正常 usage 仍显示真实 token、未知费用。
  旧 priced 和原 unknown 投影保持原行为，存储/预算 A/费用契约未改。

### 追加路径、验证和保护

本轮相对 dc772250 的净路径仅以下八项：

- `src/pkddz/agents/gateway_http.py`
- `src/pkddz/agents/gateway_io.py`（新增网关叶）
- `src/pkddz/agents/gateway_stream.py`（新增网关叶）
- `src/pkddz/server/agent_log_view.py`
- `tests/agents/gateway_boundary_support.py`（新增合成 fixture）
- `tests/agents/test_gateway_response_boundary.py`（新增回归）
- `tests/server/test_gateway_director_usage.py`（新增回归）
- `docs/reports/item96-sub2api.md`（仅追加本节）

原同输入修后 123 绿（103 协议矩阵 + 3 导演坏 usage + 17 追加对照）。新增
70 项回归覆盖三协议请求/响应 hook、读取/finally/关闭故障的合成 Key 脱敏，
真实 task.cancel（含读取错误后关闭期间取消），可信读取超时，chunked/无长度/
谎长度、精确限额、预缓冲超限、
未协商压缩、顽固清理隔离与迟到异常，以及导演正常和坏 usage。无额外真实请求。
所有 Python 运行采用独占 fixture/临时目录及原审计 socket guard，禁止上游和 8427。

原候选 67 路径中，除上述两处产品源文件及本报告外，其余 64 个 blob 保持不变；
其它全部既有 tracked 文件也与 dc772250 相同。冻结 wire/工具/竞叫事实事件、
DeepSeek、预算 A、观众 OS 隔离、95 导演原始资料、音画/BGM2MP3/12 内联 WAV/
Seed3 均未改。本轮不读真凭据、不访问上游/8427/生产账本、不改 main/PROGRESS、
不部署、不另起 worker；真实兼容探针总额仍为原来的 6/6，未新增整局实盘验证。

分层验证：agents/store **2377 绿、3 个 live 默认跳过**；server 全量扩展批次
**1001 绿**，最终代码另经预算/选席/导演定向 server **37 绿**；新增边界 **70 绿**；
代码规则及分层 **42 绿**；全仓 ruff check、
format --check、mypy（214 源文件）和 git diff --check 通过。agents 仅有既有
google-genai 未知 MediaModality 的合成测试警告，无凭据。前端旧 showmatch 协议
兼容及导演 **11 绿**，gen:types --check 确认三个生成物未变；本轮没有前端产品修改。

可追溯原例前后日志（以下路径均相对本机证据目录）：

- `before-independent.log`：94 绿 / 12 红，SHA-256
  `109d60ccd3ffc3b43c77837560a34052224585b139cb3c5ad1f75ab559e08498`。
- `before-additional.log`：17 绿，SHA-256
  `23a40ef4dffedc1ee5d2dd079a8b759788b5a804721b8cec90a5e971276d4465`。
- `final-independent.log`：123 绿，SHA-256
  `ef8087cb7554bc42813ad703482ff7d9c1a2cfae05bd205142e6a3a63aedbe24`。
- `delivered-boundaries.log`：70 绿，SHA-256
  `07f6373f15556f7f382a094516bc04022757cc9e739d25366324d2fc3dcd1cab`。
- 每项运行的同名 `.json` 保存命令、退出状态、时长及日志 hash；
  `freeze-receipt.json` 保存原材料未变和 64 个受保护 blob 的逐路径证据。
  原材料全量 hash 清单 `original-hashes.json` 的 SHA-256 为
  `6ed391dbf713fe97c87f09c5b2f7c9e8916dffa8205a05698a1393f0c3106a09`。

提交后的完整 SHA/tree/clean 收据由同目录 `delivery.json` 和交付消息给出；修复仍待
原独审定向复核，不申请或占用 main/8427 租约。

## f932 定向复核后 F1-N1 最小追加（task_46e45d6466ed）

本轮从 clean `f932de0fc98a58015bcfa5cc2695a1ede75ba6bf` /
tree `8fb3dd32a4169b3e6adea7031ed81277924072d4` 普通追加，不 reset/amend。
先以原审脚本字节一致副本复现：31 层三协议六绿、32 层三协议六红；直接调用
1/8/31 层六绿、40 层两红，共 12 绿 / 8 红。这是深信号链残留，不是原 F1-F3 回退。

产品唯一改动为 `gateway_io.py`：删除 32 节点阈值，保留既有节点身份集合检测。
有限 `__context__` 链完整遍历，遇信号仍返回原信号；遇重复节点即终止。
公开错误脱敏、异常链清除、真实取消、关闭上界及绑定隔离逻辑均未改。
新增 34 个表驱动回归追加到既有新网关边界测试文件，覆盖 32/4096 层信号、
CancelledError、带信号循环、无信号深链/循环，以及三协议响应 hook 失败不执行工具。

修后原审三协议及全部邻界 **83 绿**，包括原 20 个信号输入；原三脚本 **123 绿**；
既有 70 边界加新 34 项为 **104 绿**；代码规则/分层 **42 绿**。
ruff check、format --check（593 文件）、mypy src（214 源文件）通过。
本轮不重跑无关全仓、前端或浏览器，不新增真实调用，不读真凭据或生产账本。

相对 f932 精确净差仅本报告追加、`src/pkddz/agents/gateway_io.py` 和
`tests/agents/test_gateway_response_boundary.py`，全部仍在 dc→f932 原八路径内；
其余已放行 F1-F3 blob、此前报告及测试前缀、原审脚本/探针/日志/hash 均保留不改。
本轮仓外完整报告、前红后绿日志/命令/hash、逐路径保护及完整 SHA/tree/clean 收据在
`/tmp/pkddz-item96-signal-46e45d64/report.md` 和 `delivery.json`，待原审极小定向复核。
