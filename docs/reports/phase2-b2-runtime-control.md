# 阶段 2B2：稳定席位驱动、在途控制与可取消停机

事项50作者交付；任务 `task_5bd13cac64ee`，dispatch `ctx_faf881c8e8ed`。
工作区 `/Users/lefthand/orca/workspaces/pkddz/runtime-control-b2`，分支
`guoxiang/runtime-control-b2`，实际基线/main
`af6b3d1d0089c1407e5a09c022b487ededfc81f2`。代码与测试正常提交为
`68d55fa1bd9aad2d62f5ae96b6215ce9b37e3bde`，直接父提交为上述基线；随后
`git rebase main` 为 up-to-date。本报告另作正常提交，最终完整tip、父链、clean、
range-diff及精确tip实跑结果以仓外 `final-receipt.json` 为准，不在报告自引用提交SHA。
未写main、push或建PR；作者完成不等于独立复核关闭或Gemini最终认可。

所有新环境、缓存、输入副本、命令、失败、SQLite、身份/审计/WS事实及回执只写
`/tmp/phase2-b2-runtime-control-ctx_faf881c8e8ed/`（下称E）。正式装配、测试、
Git、保护与格式命令经E/run.py记录真实argv数组、cwd、执行开始完整HEAD、exit和
单调wall；原始stdout/stderr分别保留在E/commands，final-receipt.json汇总并哈希。
初始只读源码/技能发现保留于派工聊天工具记录，不冒称这部分也有独立runner JSON。

## 授权与精确来源

已完整读项目适用05/06、pyproject、Q026、B1报告及最终裁定，未发现适用祖先或项目
AGENTS.md。本卡依原Gemini响应 `msg_a50d6ff03df0`（请求 `msg_52fae890be5f`）与
补充 `msg_d8f6c7c5544b`（请求 `msg_e9d877391d80`）合并实施；补充取代旧歧义句。
原文、启动矩阵、补问、B1终审共五来源的完整bytes/hash在E/sources-before.json及
verification-sealed.json，前后严格相等。两份B2裁定SHA256分别为
`9ba8a0dcd40ea1dfdc305caa383fb4b3082bdcde49d00b65827dc2d60eaa84b8`、
`1f9c5b825c5370c9dfd891b2f3aa7ef88d87a3f0dccee064dc001d5f0a0f4991`。

原裁定第2节写 `build_player_view`，实际af6没有该符号。作者首轮mypy因此失败并保留
日志，向协调者提问 `msg_d3c1e65113e4` 后按回信 `msg_bdff5fa8a8dc` 精确校正为
既有公开 `from pkddz.engine import build_observation`。参数及玩家窄投影语义相同，
用 `TypeAdapter(JsonObject)` 做值等价容器转换；不新增别名、不导入私有TypedDict、
不复制投影或使用全知dump。回信摘要归档E/api-name-correction.md，明确不是新增
Gemini原文。测试逐值对齐公开函数输出并核对零查询消耗、无原始事件或三家手牌。

## 实现行为与有限边界

- `runtime_driver.py` 为每game/seat缓存唯一稳定窄门与真实BaseAgent，保留席位history。
  门完整委托prepare/dispatch/fault/suspend/resume/execution_scope；未绑定拒绝。
  只有该局唯一循环Task且本门没有在途run_turn时可同步rebind，新turn还须上次完整
  ACCEPTED且无暂停见证。核对真实game/seat/turn、原TurnRuntime及engine、connection、
  tools/lock和budget引用；同turn恢复保留原桥、pending及request_id。
- 每席工厂懒调用一次，None缓存为外部席，干净退出等待外部提交及装配方再次launch。
  非None立即核验BaseAgent类型、audit固定game/seat和connection严格is。只使用显式
  注入的假/可信Provider、价格及模型设置，不读配置、凭据或自行构造live客户。
- 每局一个受控Task：DEALT先走B1 start；PLAYING且无hold/closing时构造公开玩家观测，
  await真实run_turn，再在全部工具/引擎/控制锁外drain。仅ACCEPTED且仍可运行才继续；
  SUSPENDED、FORFEITED、TERMINAL或None均停止。外部入口不被自动接管。
- `RuntimeController`公开launch、suspend、resume、control和close；launch同步填任务槽，
  拒活Task、hold、隔离或关闭。依赖、回调和有限正timeout均显式守卫；根只增
  AgentFactory、RuntimeController、StopWait三出口。可信装配只建立一个控制器管理该
  registry；没有全局可变注册表或第二引擎、账户、每局控制锁。
- 控制只复用runtime.control_lock。suspend先hold，再cancel并有界join；等待期间
  不持工具锁，完成后才短持原工具锁核真实状态。DEALT/终局拒409；已拥有SUSPENDED
  幂等零重复事件。旧目标已ACCEPTED换turn则409并保留hold，新账户不冻结、不误罚；
  第二次显式suspend可针对新turn，resume可解除hold重新驱动。
  通知drain后返回前再同步核对真实SUSPENDED及gate/manual归属；若期间另一显式resume
  已完成，暂停请求返回409，绝不把PLAYING作为暂停成功响应。
- 同turn尚未activate或无活driver时复用B1 manual_locked。registry仅抽取两个已持
  控制/工具锁的manual方法；原公开签名、早退幂等和通知位置保持。AST核对原预算冻结
  →持久→seq及恢复顺序，全部其它既有方法AST精确相同，见verification中的extraction。
- 门的暂停见证只来自原桥suspend前后公开状态、TurnSuspended末尾seq和原turn/budget；
  预算冻结依既有RetryRunner先suspend再委托的公开调用契约，假时钟实际验证不计暂停
  间隔。原桥恢复成功且PLAYING才清见证。controller只公开调用agent.resume，原桥
  再核权威所有权；仅此窄调用捕获PricingError/ValueError，原GameBoundaryError保留，
  其它静态409，hold保持且不重启。零跨包agents私有字段/私叶导入/类名反射。
- 模型取消照计未知耗时、真实审计费用不完整；工具取消按T20 UNKNOWN结算，不偷退款。
  已缓存失败提交可同request_id重放而不重执行；无可信缓存的未知查询仍按原T20抛
  UncertainExecutionError并暂停，不把它当成可以盲重试。平台退避中取消只一条暂停且
  不自动恢复；ProviderSuspended可以明确人工恢复，未解费用/不安全输入持续拒绝。
- StopWait默认公开asyncio.wait加timeout，注入布尔仅为等待结果，不替代task.done。
  超时仍活或等待者取消时保留强引用及hold/isolated，不清槽、不开第二Task、不释放
  DB/runner_lease；隔离活期间控制及close拒503。只有真实自然done后解除隔离，hold
  仍在，后续可受控暂停或重试close。无wait_for吞取消Task、私有Task字段、uncancel、
  猴子补丁或强杀线程。
- close首await前closing封准入，专用实例close_lock序列化，逐局用同control_lock停
  受管Task。任一仍活隔离Task或等待者取消均不调registry.close；确认全部受管Task
  完成后才委托B1有限通知排空、关连接和释放lease，取消/重复/并发关闭可重试。
  Provider/SDKHTTP属于外部可信构造方，controller绝不调用其close。

补充裁定明确保留B1关闭前提：可信装配方先停外部HTTP/MCP准入并排干外部业务，
含已交出的runtime/session/engine引用，再调用controller.close。本类只兑现自身
driver停写，不撤销旧session，不声称任意仍写入下原子关闭或未授权C的整app停机。
B1有限通知、AfterCommit主动CancelledError、SQLite与WS非跨资源原子、无outbox和
进程崩溃不保证永送达的原契约均保持；未改engine队列或原取消审计归属。

## 验收与真实证据

全部为作者本机实跑，CPython **3.13.7**、冻结原uv.lock及all-extras，独立venv与
UV/TMPDIR/ruff/mypy/pytest/Hypothesis/npm缓存。真实BaseAgent、B1桥、SQLite、正式
FastAPI/RefereeApi/MCP、TCP导演WS、ShowTimelineSource及本地PCM贯通；供应商、时钟、
退避/stop门显式注入。未用串行Bot或静态成功桩替代核心。

| 验收                                                                                                                                         | 本卡入口与见证                                                                                             |
| -------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------- |
| 三席跨至少两次同席真实turn、history、新桥七引用、旧桥隔离、初始窄观测零查询、混合外部席/跨局、错误工厂                                       | test_runtime_driver.py；bridge-trace.json保存1至7回合实际bridge/TurnRuntime/Task/engine/DB/lock/budget身份 |
| 模型取消同turn/原桥/稳定逻辑请求及UNKNOWN费用审计、pending多工具/固定提交ID、未知查询不重执行、平台退避/耗尽/输入/价格                       | test_runtime_suspension.py；model-resume-facts.json、真实SQLite事件与llm_calls                             |
| 初始activate前、ACCEPTED换turn409+hold、第二次显式控制、双控制、原B1锁、停止者取消、无主暂停、类型守卫                                       | test_runtime_control.py                                                                                    |
| 不合作吞cancel的有限门自然释放、真假StopWait与真实done、单Task/强引用/lease blocked、503、全部停机、关闭者取消/并发/重试/借用Provider不close | test_runtime_shutdown.py；live-isolation-facts.json与真实跨进程lease探针                                   |
| 正式HTTP鉴权/409/503、唯一app hub提交后导演序号去重、外部MCP同账户提交、Show同rev刷新与真实WAV/包络                                          | test_runtime_control_protocols.py；protocol-facts.json与实际SQLite                                         |
| 完整真实对局终局精确取消不误罚、仍活driver的等待者取消、外部session先排干、普通PLAYING幂等                                                   | test_runtime_control_edges.py                                                                              |

工作树阶段本卡51项加rules/layering42项为 **93 passed**；原独立输入机械副本
**36 passed**，仅conftest工作区路径替换，其余五输入逐字节同原件，断言AST hash不变，
diff与来源/copy/hash详见E/input-proof.json及input-*.diff。它们属于本轮作者重跑；
原独立审查结论及Gemini源码认可仍归原作者，不冒称本卡独立审查已完成。

最终含本报告的精确tip按顺序亲跑并由E/final-receipt.json逐条列结果：原B1专项
89、新关闭7、独立36；四目录engine/tournament/server/agents加rules/layering；
ruff format/check、mypy、diff、保护与字节证明；**默认全仓只在最终tip跑一次**。
报告不预写尚未执行命令为成功；交付回执包含真实结果数、耗时、stdout/stderr hash、
最终tip与报告hash。65项排除（3 live/60 perf/2 slow）及既有google-genai
MediaModality warning按实际输出归属列明。历史Python3.12.0 traceback formatter
兼容失败仍归Q026旧证据，本卡不改冻结agents/原测试来追全版本绿。

## 失败记录、保护与复跑

所有阶段失败原样保留，E/correction-patches.txt记录实际应用的局部修正patch。
首版引用不存在API、TypedDict到JsonObject的mypy类型错误、测试误对暂停预算reserve、
测试嵌套循环/长行/语句数、协议夹具继承旧媒体白名单、证据辅助将Pydantic误当dataclass
均在本卡修正；没有改冻结原测试或成功条件。协议503原预期内部异常文本，实查冻结
app.py会统一输出Resource unavailable，按真实既有HTTP契约修正；失败后的非合作门
清理同样先释放并await自然done，再重试close。初期工作树检查的HEAD仍是af6，不能
冒称af6 clean源码实现已通过；最终精确tip结果另有完整回执。

保护快照收集37个明确旧证据/来源根、558242项，before规范manifest SHA256
`e4bb21d284977c3cc9e46579b429f4e0db78c34d8c957aea70b3451e525418f9`；最终快照
逐项比对，保留普通文件bytes/hash、mode/mtime、symlink目标及特殊文件元数据，不跟随
symlink、不读FIFO。仅收集明确项目/来源，不遍历家目录/云目录；旧失败、攻击、日志、
环境、manifest均未改删。全部509个非白名单基线tracked mode/blob/work bytes严格
保护，特别agents、engine、旧B1测试/报告、中央05/06/QUESTIONS/PROGRESS、配置和锁。
生产仅两新叶及最小registry/root变更，最终行数248/280/298/45，均<400且函数≤40，
无规则豁免、压行、checker/06修改或隐增生产叶。实际main仍af6且clean，未获main写权。

三生成物不跑gen，逐字节对af6保护：types.ts SHA256
`6171639d9a2cc140d22a89acd9b3a36fa1051d21aaf04eacae5456f30bb3ee95`；
contract-samples.ts `53a7ab0bf7230f3096f9f2a872490ec97d5aa8c2d671bcddf437d2251012c45c`；
contracts.schema.json `bca399751e3ab929a661702769322def8b3cafbd7de658e88abbc262c738d7ae`。
本报告只用冻结web package/lock的新副本npm ci --ignore-scripts所得
**Prettier 3.10.1** 格式化/检查，不修改web或锁。

复跑入口为E/reproduce.py，接受全新输出目录和已有最终tip独立checkout；拒绝覆盖旧
目录，机械映射输入并留diff/hash，建立3.13.7冻结环境，执行上述完整定向/默认及静态
门槛并输出真实命令回执。E中的protection、verification、input-proof、最终回执和
原始日志均保留，复跑不清旧资源。

本轮无helper、main/中央/C写入、serve/静态托管、push/PR、GUI、探旧业务库锁、唤醒
其它代理、真实供应商/模型/付费/live/slow/perf。租约探针仅针对本卡新临时库。
不宣称M4/M5/AC12、OBS/3D或真实模型完成；后续为独立复核→架构终审→协调者另授
唯一main租约，本报告不自行宣布这些后续门槛关闭。

收尾作者源码复查补充：候选 `49c775ea4d96f799353d7cad7304b7f5fa4e75da` 已实跑
96/36/2943及默认4749/65，但随后新增两个严格边界探针在同一干净候选上均真实失败，
旧成功与失败均完整保留。第一项是暂停等待导演通知时另一次显式resume已完成，原请求
会返回PLAYING；第二项是旧turn已被外部可信引擎推进，原桥resume无操作返回时，gate
错误清除了尚未实际恢复的见证。仅本卡两生产新叶分别增加返回前事实/归属核验，以及
resume前owned见证守卫；两原始探针不改断言由2 failed变为2 passed，增量diff见
E/commands/edge-fix-diff.stdout，旧候选源码副本在E/source-before-edge-fix。
新增相应两项仓内测试，本卡最终为53项；因这两处生产修正，旧候选全仓结果不当作最终
结果，修正后的最终精确tip按规范重新实跑一次默认全仓。最终实跑使用sealed-*命令标签，
旧final-*标签保留其49c候选SHA；两者不混用、不改写历史日志或独立输入。

阶段2B2最终源码认可与唯一串行合入记录
------------------------------------

本次属于任务 `task_4e8fd74181cf` / dispatch `ctx_76c493bcd204`。协调者已另行正式
授予本轮唯一main租约、本报告追加及PROGRESS末尾唯一阶段2B2事实行写权；该权限
来自协调者，不能由架构消息自动产生或向后续卡转授。初始作者分支为干净
`19a522a7364c641690806c615fd64b6596e52ad9`，实际main工作区
`/Users/lefthand/pkddz` 为干净 `af6b3d1d0089c1407e5a09c022b487ededfc81f2`。
正常 `git rebase main` 为up-to-date，原三笔range-diff逐笔等价，无改写既有提交。

已完整读取独立 `/tmp/phase2-b2-independent-19a522a/review.md`（SHA256
`3aab7ab85519c223a3dd62b8bf9e4543ccbf0613e1005e44e37f886d3603adc7`）。原独立
在精确19a完成源码审查，原B2 53、B1 96、独立36、原edge2、新独立8及公开503控制1
均亲跑通过，声明前提内无新增产品阻塞。新增8项最初7过1失败属于裸session冻结
过渡窗口的oracle错误：公开BudgetError由PlayerAccess映射静态503，修正本轮探针后
8过，并另用公开PlayerAccess证明503；原失败、修正diff及独立封版调用错误全部保留。
这些属于原独立审查者实跑和结论，本轮不改其输入、不冒称本轮新增独立审查。

Gemini响应 `msg_ea2f77e6dca4`（请求 `msg_65a7d09f6d5b`）已只读整卡源码终审
认可精确19a无阻塞，明确认可3根导出、观测API名 `build_observation` 校正及最后两
edge修正；原文位于 `/Users/lefthand/.orca/bots/bot/gemini-phase2-b2-final-ruling.md`，
SHA256 `f673a38a9da644bbdd23743c0ca1e6044cb2ac6c372266674ac06768e5e13e3b`。
Gemini未亲跑测试，原mypy错名与TypedDict类型失败仍归原历史，不改写为从未失败。

本轮全部15个获批代码/测试path、mode、blob严格等于19a；只追加本报告与唯一进度行，
原报告完整bytes前缀及全部历史失败保留。相对af6范围恰原16路径加PROGRESS共17。
原509个保护对象中，只有PROGRESS取得单行追加授权，旧完整前缀及唯一行分别核验；
其余508个tracked mode/blob/工作bytes严格不变，不把新PROGRESS blob伪称509全等。
旧18个server根逐对象身份与新增3出口不变，所有agents/T21、engine/store/tournament/
show/tts/CLI、冻结server叶、Q021、web、05/06/QUESTIONS、Schema、配置和锁均保持。

本轮唯一新证据目录 `/tmp/phase2-b2-approved-main-ctx_76c493bcd204/` 的receipt.md/
receipt.json记录实际最终完整已合SHA、父链、两侧tree/clean、三笔重放映射、实际
ff-only前后SHA/stdout、每条真实argv/cwd/开始HEAD/exit/monotonicwall及输出hash。
最终文档仅正常追加一笔提交，实际SHA由仓外回执给出，不为自引用重复追加事实提交。

在最终含本段的精确HEAD，分支先亲跑四目录engine/tournament/server/agents加
rules/layering（2945项门槛）、ruff format/check、mypy、锁内Prettier3.10.1仅本报告、
diff及全部对象/前缀/来源/三产物byteproof。仅分支全通过且即时main仍af6/clean、
祖先成立时，才以精确已测完整SHA本地 `git merge --ff-only`；合后实际main在同SHA
再次亲跑同套门槛。新CPython3.13.7及两侧venv、UV/TMPDIR/MYPY/ruff/pytestbasetemp/
Hypothesis/npm缓存全在本轮新目录，实际import须来自各自checkout，不写旧环境或锁。
所有实际完成结果以该仓外回执为准，不在合入前预写未来成功。

按15blob全等且main未变的批准条件，精确复用原独立19a的53/96/36/edge2/新增8+
公开503控制1及真实HTTP/MCP/WS/SQLite/Show/Media链；原53/96已包含本轮定向。
作者精确19a `sealed-default-once` 的4751/65/1既有warning仅按原SHA实跑归属复用，
不是本轮新tip默认全仓。旧49c的4749、原edge失败与工作树修复结果保持各自归属。
本轮不重复默认全仓、gen或GUI；4定向排除与既有google-genai warning按实际输出列明。

原37根558242项、作者E及独立审查证据全树和来源只读保护；本轮初始41根677470项
完整manifest SHA256为 `8007daa6f2538677d34a41dd727413cf58e58107a57ef73a3b5dbd1ce83b5677`。
后续前后核对将作者报告/PROGRESS、main获批17路径与必要Git/目录变化单列，不声称
授权workspace全树零变；不覆盖旧日志、manifest、脚本、输入或清旧资源。三生成物
仅逐字节对af6证明，未运行生成器；报告使用冻结web package/lock的新副本所安装的
Prettier3.10.1，未改web锁。保护、复用及必跑结果均随最终回执封存。

可信同loop、显式factory注入、外部HTTP/MCP先停准入并排干写者、有限通知、无跨
SQLite+WS原子事务/无outbox及Provider生命周期归外部构造方等边界完整保留。
不宣称整app生产serve或M4/M5/AC12/3D/OBS/真实模型完成；无新增Q号/05/QUESTIONS
登记，无C/serve/静态托管、push/PR/helper/GUI/探旧锁/唤醒/真实供应商/付费/live/
slowperf。本轮实际完成后以明确回执释放唯一main租约及本报告/PROGRESS权，事项50
由协调者据完成回执另标Done，C须释放后由协调者另问精确设计，本任务不继续。
