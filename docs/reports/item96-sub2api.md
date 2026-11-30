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
