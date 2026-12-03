# 现行技术裁决参考

本页从六份 Q-017～Q-023 冻结裁决及 Item #96、#97、#102 等历史报告提炼现行约束。
历史验收过程、测试数量、原始截图与故障记录见 Git 历史；它们不代表当前提交重新验收。
技术字段以 [接口规范](../05-interfaces.md)、[需求及 FR/AC 编号](../02-requirements.md)
和冻结 [wire v0.6 schema](../schemas/wire-v0.6.schema.json) 为准。本文不另造契约版本。
Q 编号保留用于追踪；原内部会话、个人路径及部署收据不作为公开文档入口。

## Q-017：八字段 overlay 与事实求值

OverlayPayload 固定为 `status`、`landlord_seat`、`turn_id`、`seat`、`hands`、`cards_left`、
`last_move`、`scores` 八个字段，禁止额外字段；具体类型和 nullable 边界
遵循接口规范。hands 使用规范点数文本，不包含物理 card_id、底牌或 seed；
cards_left 与各席文本长度一致。王炸沿 Q-004 的 rank 14。
主 overlay 轨从 0 连续覆盖至时间轴末端，CREATED 零时长特例保留。
PASS、暂停、正常终局出空手和判负保留分别按真实事件折叠；不能用新动画改写比赛事实。
编辑 pause/slowmo/think 等后重新计算相关边界，任意正反 seek 均由事实确定同一状态。
Q-006 的正式分与表演倍数分开；Q-014 的费用完整性必须 fail-closed，未知 usage
不能作为已知零费用。

## Q-018：幂等响应

`duplicate` 是可选 boolean，默认 false，非 required、非 null。非重放时省略；
可信 owner 持久缓存命中时，仅在响应副本加 `duplicate=true`，保留原全部字段和原因。
不得改缓存、重复计费、追加事件或扣非法机会；未缓存预检和错误 seat 猜 ID 必须省略，
不得泄漏原响应。条件序列化必须同时保留 `ok` 等既有字段。

## Q-019：同步握手与可信角色

WebSocket `/ws/sync` 必须显式提供唯一 `role=director|stage`；缺省、重复、非法角色
握手拒绝 400。token 禁入 query。director 使用独立 referee token，常时比较；浏览器
以 `pkddz-sync.v1` 与 `pkddz-auth.<token>` 子协议传递，只回显 sync 协议。
本机 CLI 可用 Bearer；两种凭据并存必须相同，否则 401，不降级为 stage。
stage 仅允许真实 loopback/testclient 对端匿名只读，不信任转发头，不因额外 token 升权。
Origin 存在时只允许 http/https 的 localhost、127.0.0.1、::1（IPv6 用方括号）；
缺 Origin 只对本机对端放行，非法 Origin 或非本机 stage 拒绝 403。
非文本或非法 JSON 关闭 1003；stage 上行或 director 违反 Schema/方向关闭 1008，均不广播。
director 只发 playhead/camera_override/load，stage 只接这些广播；event 仅服务端到 director，
外层 game_id 必须匹配事件。握手权限由服务实现，不能以结构 Schema 替代认证。

## Q-020：唯一机器源与生成类型

`wire-v0.6.schema.json` 是 Draft 2020-12、`urn:pkddz:wire:v0.6` 的权威机器源。
六命名入口是 Timeline、Clip、Marker、OverrideFile、WsMessage、OverlayPayload。
对象 extra forbid，字段必填，只有明确 nullable 字段允许 null；数值必须有限，拒绝
NaN/Infinity、解码溢出及 bool 冒充 integer。seats 精确唯一覆盖 0/1/2，clips 至少含初始 overlay。
sfx 保守接受 `Record<string, JsonValue>`；递归 JsonValue 不得用 any 替代。
六种 override edit 是 set_camera/set_taunt/insert_pause/slowmo/set_think_ms/add_marker，
按 op 判别并遵循各自数值边界；不根据示例擅自补字段。
真实 Event 和 RefereeView 由后端只读导出；生成器解析真实 JsonValue 注解，避免空 Schema
或重名。前端三份生成物必须确定性同步，禁止手写类型。Schema 只保证结构，事件折叠、
时间范围、权限、音频引用等语义仍须运行时校验。

## Q-021：覆盖发布故障、隔离与备份

HTTP 503 仍为 `{detail: str}`；普通值为 `Resource unavailable`，唯一新增静态值为
`Override publication outcome uncertain`。发布前确证未发布或核验可见旧状态恢复用普通值；
replace 后发布 dir fsync 失败且回滚失败/无法核验恢复，立即按 game_id 隔离并用不确定值。
仅回滚后 dir fsync 失败、已核验可见恢复时用普通值，只承诺当前可见，不承诺掉电持久。
同时保留发布与回滚 fsync 两项故障，不覆盖前一个错误。
内存集合与同目录最小无秘密持久标记双层 fail-closed；标记存在、损坏或不可读均拒绝
该局 GET timeline/PUT overrides。标记落盘失败也不能绕过当前进程隔离。
不写 events、不造 rev、不影响其它局及该局其它裁判只读查询；无自动修复/盲重试/恢复 HTTP。
人工核验覆盖文件和备份后显式移除隔离标记。

备份四规则：正常发布且 dir fsync 成功可删；replace 备份回原位已消费无需再删；
回滚保留独立备份且回滚 dir fsync 成功可删；回滚 dir fsync 失败须保留独立备份，
直至后续目录持久化确认。不得销毁最后已知完好副本。wire v0.6 字节和字段保持冻结。

## Q-022：工具 owner、尝试临界区与恢复

最终采用实例 claim/Task 身份锁，不采用全局 WeakKeyDictionary/ContextVar。
绑定真实 engine/连接/game、唯一 runtime 和 provider/context 账户同一性，保持七字段
LifecycleBinding；子 Task 不继承持锁权。完整 attempt 在临界区，重试退避在锁外。
安全 JSON、异常图、一次 PLAYER_FAILURE、安全 ToolCalled 与内部 ToolResult 边界均保留。
仅已确证 COMMITTED 的同逻辑 request ID 重放原失败；纠正使用新 ID，不虚构跨重启身份保证。

`record_input_failure` 内部封套仅 `failure_kind=input_validation`、安全非空且≤64字符
`request_id`（否则 null）、嵌套已脱敏 `input`。正常 submit 仍仅六白名单字段。
恢复必须核对真实失败事件、封套、无动作/拒绝/缓存；矛盾抛 GameBoundaryError。
普通 ok=false 不猜输入失败，无 ID 只计次数，不重验脱敏 input、不恢复秘密或重开 COMMITTED。
处理顺序：安全 ID 校验 → T-10 严格 owner 业务缓存 → 本座已知失败 → 实时预检。
KnownInputFailureError 映射固定 PLAYER_FAILURE，无新 attempt/事件/二次扣费，跨席不泄漏。
不增加外部 query wire、事件类型、DB schema 或新的恢复身份；不放宽 Q-015 预算边界。

## Q-023 与工程规则

Q-023 仅记录 `cli.py` 的 `stats` 声明行原有 PLR0913 例外：Typer 七声明立即封装
StatsRequest。它不授权其它函数或全局配置放宽；[编码规范](../06-coding-standards.md)
的函数/文件边界、一级依赖公开接口与固定上游快照例外保持。历史过程报告里的源码批准
与实跑结果各有归属，不能以文档批准冒充业务或 FR/AC 全体验收。

## Item #96 / #103 / #105 / #106：供应商与安全边界

网关仅从显式私有 env_file 加载 SUB2API_BASE_URL 与该文件的三家独立 key；无配置时
不搜索文件、不读取 ambient env。父目录0700、文件0600常规单链接、NOFOLLOW、重复变量拒绝。
实例 origin 必须严格 HTTPS 根 origin，无 userinfo/query/fragment；不允许 HTTP。
旧格式 `{"env_file":"..."}` 和 SUB2API_* 变量名保持兼容。三家原生协议与原模型名保持，
key 随 origin/protocol/model 绑定，目标变化不得沿用旧 key；禁重定向及 credential version
核验保持。在线供应商设置只影响下一局，每局冻结配置；公开响应不含密钥/私有路径，
脱敏仅作用可变值，不损坏协议字段名。
未知费用不伪造为零；预算严格开启时 fail-closed，明确关闭限制时可采纳合法但缺 usage
的 Unpriced 响应，并保存未知证据（Item #106）。PydanticAI 适配保留工具、安全、
取消/超时、Anthropic 完整性和错误值级脱敏边界；文档不承诺真实模型质量或账单数额。

## Item #97：本机持久运行

启动、检查与迁移基于显式私有 manifest；运行数据、凭据、账本、journal、音频、覆盖文件
独立于 Git 源树。迁移须在源锁与 SQLite BEGIN IMMEDIATE 内校验并独占发布目标，
不覆盖既有安装，不以历史部署目录作为公共示例。前端构建可输出仓外目录，源码清理
不构成刷新运行中的安装或启动服务的授权。

## Item #102：物理席角色快照

两 create API 可省略 roles，或提供物理席 A/B/C 三元组：display_name 1–16字符，
custom_style≤240；persona_id=pepper/tvb/sichuan/neutral/custom，voice_profile=playful/tvb/sichuan。
custom 必须有风格，preset 必须空 custom_style；严格字符串/元组/枚举/extra forbid，
拒绝控制、格式、HTML/tag 字符。JSON 引号保护名字和风格，不作为工具/规则指令。
角色仅影响演出，Bot neutral/custom 固定友善降级，不声称理解自由人设，不自动试音。
本机保存方案仅改变下一局输入；当前局从服务端不可变快照取名、Prompt、声音与字幕。
昵称不替代真实 agent/provider/model/participant 身份，立绘按可信 participant ID 映射。

私有 `seat-role-snapshots/<game_id>.json` 保存原选择、resolved 全文本/voice 与 canonical
SHA-256 identity（完整性/缓存用途，不是认证）；逐层 NOFOLLOW，目录0700/文件0600，
fsync 后独占 link 发布、拒覆盖，读取拒错局/损坏/额外字段/权限或链接错误。
准入锁内同步发布快照，在 facts/journal/launch 前，无 await 取消窗口。
旧局真正缺 sidecar 才回退默认，GET 不补造；叫抢 opening 失败保留 owner 供显式停止。
编译沿真实 engine_to_physical 映射，角色 hash 参与经典/叫抢及嵌套 play revision；
导演仍 base_rev+1 与409。role_labels 仅公开名字/voice_profile，本席风格只进本席 Prompt，
跨席公屏只有公开动作、名字与已接受 taunt，不含私牌、reason 或风格。reason 是观众演出，
不读取隐藏 CoT。1800ms 发牌不增加 TTS、模型或演出等待。
原12句 inline WAV 与完整 SpeechRequest fingerprint/缓存保持；profile 决定音色，
缺选择旧局才按物理席默认，地主轮换不换音色。迁移/备份须与 facts/ledger/journals/audio/
overrides 一并保存角色 sidecar，损坏或链接拒绝，不可单独删角色目录伪装旧历史。

## 演出、契约、音频与验收范围

T-28 的生成契约、T-29 的纯 timeline 求值与 T-30 导演恢复共享同一事实源；前端不另造
引擎事实。导演保留 unknown/ACK、不确定发布候选、来源校验与有界 GET 恢复。
T-31/Item #100 的专业舞台、大屏与欢乐布局都是现行入口；手工 fixtures 保留可复现方法。
T-32 的 VRM 为 opt-in，catalog 默认空，真实素材及 retargeted clips 须另行批准；
现有程序几何和离线合成骨架测试不代表真实 VRM 或原生1080p/30fps验收。
音频默认静音，用户解锁；bid/play 共用 StageAudio 单 Context，保留 duck、终点播放、
去重、取消、缓存和资源释放。音频失败不阻塞事实驱动，不擅自生成云声音。

T-33 录制校验与 T-37 有限基础离线渲染保留公开 opt-in 入口及 [OBS 指南](../obs-setup.md)。
30fps CFR/终点政策和显式音轨/有限取消保证不扩大为整局录制完成；跨回跳栅格开放边界
仍存在。真实 OBS、整局成片、3D/VRM/长局性能、真实语音同步及 AC-12/M5 不因历史
源码验收或本次清理自动达成。AC-03 的 UD-001、AC-08 与 AC-09 等历史验收结论
仅适用于当时明确的规则/费用/依赖树，不能外推改动后的实现或真实收费测试。

最终五张角色素材来源与哈希、BGM 再分发待办以及 oracle vendor Apache 许可边界
统一见 [资产说明](../../assets/CREDITS.md)。全部56份过程报告与17份旧证据已退出活动树；
历史全文可按旧路径查 Git 历史，现行规范优先于旧报告中的“尚未合入”时态。
