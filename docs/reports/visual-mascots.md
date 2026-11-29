# 事项65 v2：2.5D 原创立绘与 3D 牌桌

本次交付为五类实际 WebGL 立绘立牌、3D 家具与六特效，以及 F1/F2/F3 修复。
基线 `7dbae262981363f4393c8f594114dcb83ae52f9d`；独立 worktree
`/Users/lefthand/orca/workspaces/pkddz/visual-chibi-v2`，分支
`zgx949/visual-chibi-v2`，起始 clean。精确交付 SHA、tree、clean 和各证据的 SHA 绑定
记录在仓外 `delivery.json` 及协调回执，避免报告自引用。

事项75已明确批准“确认风格，立刻开工（先接入DeepSeek/GPT原图+同风格矢量立绘占位，
配额恢复后热替换）”；本次以该批准和 `msg_51edd55b0edb` 交接契约覆盖旧几何人物方向。
旧 `1a4f4e3b59b705e920d6d850ea74c877ca6f2143`、旧审查与原527项结果仅作历史，
未 cherry-pick 或合并该提交；旧61项新增测试不计入本次数字。
`git merge-base --is-ancestor 1a4f4e3 HEAD` 返回1，旧提交不是新 HEAD 的祖先。

从该精确对象读取并普通提交的基础设施为 `toon.ts`、`furniture.ts`、
`effect-shapes.ts`、`effects.ts`、`decorations.ts`、`placeholder.ts`、`camera.ts`、
`scene.css`，其中坐标、路径和锚点按新形象重写。旧 whale、robot、scholars、
mascot-parts、mascot-motion、mascots 与旧画廊、几何专属测试均未进入本分支。

## 五图来源与替换条件

所有资产位于 `web/src/stage/scene/assets/chibi/`，以静态 ES import 交给 Vite。
五图均实测为512×512、8bit RGBA、透明背景；身体中轴约x256、足线y502/503，
上沿y16–24，发型、尾巴和花饰保留自然宽度差异。没有新增后端路由、依赖或外网素材。

| PNG          |   字节 | 文件 SHA256                                                        | 解码后 RGBA 像素 SHA256                                            |
| ------------ | -----: | ------------------------------------------------------------------ | ------------------------------------------------------------------ |
| bot.png      |  61791 | `c62ace4f99893f7968f3b6ace35dc5110d373d610c805497fd486de3d9c51ebf` | `adbe5359379618f10393ac1f909f0d4f1e4cef30f853005ded7696c59620eb60` |
| claude.png   |  68704 | `6b5d70801937b4c628f984a07d570dd498c15d5ed10e046051833d2132f78f27` | `2fb1de17eb5e8d36739e70295eb911fae73edf5906606d1765ab929fc8e81b0c` |
| deepseek.png | 278503 | `5b8d5fe781c695330196686a47975e79f7c68df80bf3a7c6d86521395f48d2b6` | `0f74ad662f3e2b10929e0f36d2ac751a2ef30e8f1f2c5d00dd2f91d9a45ac749` |
| gemini.png   | 100186 | `c814c0202977dc31594e8f79856ea82d1cea0b2f09b14b74c2ef323aea11bc42` | `6cd8e8def13f236ec6332a08343c9770d96a6a4f2598e80cfad39bfa1dce09e5` |
| openai.png   | 255265 | `e33f6ae360e641798e42d92f48339936933e1e960734a3b5e16c999656e5760f` | `e54835e30ddecd09937c158d5818e6e337c5a2ebe37ef7cc01652513ae4c1f45` |

DeepSeek和OpenAI两原件仅复制、未编辑，源目录为
`/Users/lefthand/.gemini/antigravity-cli/brain/d70e6167-78fc-4d51-b6c7-bce680ef86f8/scratch/chibi-characters/`。
复制前后字节与主人给定hash一致，已先实看原件；保留原图耳、角、发型、服装和颜色。

Claude、Gemini、Bot仍为**待最终原图替换的三项原创矢量占位**，可编辑源为
`src/claude.svg`、`src/gemini.svg`、`src/bot.svg`。三者分别采用橙棕短发/太阳花/
奶油金领斗篷，蓝紫双马尾/猫耳/蓝粉异瞳/星披肩，薄荷青助教帽/呆毛/怀抱扑克牌；
完整大眼、发型、衣着、鞋袜、表情、描线、渐变和高光均保留于SVG路径。
两原件是本仓原创AI透明立绘；三占位是本仓原创矢量渲染，无第三方抓取，
这些视觉名称不代表模型或SDK已接入。

确定性栅格化命令（在本worktree运行）：

```sh
node /tmp/visual-chibi-v2-ctx_912a88943ff3/rasterize.mjs
```

该脚本使用独占 `playwright-core` 与本机 Google Chrome 158.0.8127.88，
独占profile、512×512 viewport、DPR1、透明背景，直接绘制SVG后截图，不使用字体、
随机数、第三方皮肤或ImageGen。源hash、完整脚本、工具条件和重复栅格化比较见
`rasterization.json`、`rasterization-repeat.log`、`assets.json`；像素hash采用PNG解码后的RGBA。
`rasterization.json` 中另列SVG canvas像素hash，两种栅格路径的hash分别标明。
未来按相同文件名、尺寸、透明边距、足线和头顶注册替换PNG，仅需改PNG并正常重新构建，
无需修改TS、锚点或模型；本次没有声称生产环境已经支持运行时热更新。

## 角色与资源所有权

每rig独占PNG Texture、PlaneGeometry和材质，设置 `SRGBColorSpace`、
`transparent`、`alphaTest=0.025`、`DoubleSide`、无灯光染色的立绘材质。
微厚亚克力底座、浅色边缘和说话光晕与真实3D绿绒牌桌、香槟金边、椅子、牌背堆同场渲染。
`chibi-facing` 在显式提交时采用实际相机四元数，五镜头均展示正面，不出现侧向纸片边缘。

`bodyPivot/hatAnchor` 明确分层；五图头顶Y分别为2.557、2.552、2.526、2.541、2.567。
帽优先hatAnchor，其次head，最后scene；没有DeepSeek特判。乱席[2,0,1]与地主
0→1→2→0均按真实seat工作，飞牌沿实际行动座位采样，重复清理没有残帽。

七动作包含呼吸轻摆、歪头、前倾出牌、得意弹跳、后仰抖动、欢呼弹跳、低头压缩；
mouthOpen驱动微弹跳和底座光晕。apply只依赖anim/progress/mouthOpen/timeMs，
没有随机、累计时钟、RAF或useFrame。同时间正反seek、持帧及跨页面重挂载保持精确PNG
和逐节点矩阵相等，未使用像素容差。

PNG异步完成前Texture已有owner；失败释放部分构造，晚到成功在卸载后释放，晚到失败
由allSettled等待所有已开始任务后处理。每个owner的geometry/material/texture去重、
幂等释放，不触碰另一rig。`loadRigs` 保留同步短路、已开始异步等待、所有成功rig释放
和SecurityError优先。显式catalog自有键优先loadVrm，其后精确别名，再未知placeholder。
F3：NFKC/lower及 `/[\s_]+/g` 覆盖tab、换行、NBSP和下划线，`Greedy\tBot` 已锁定回归；
原型键、裸arena-id和子串均不误命中。

## F1/F2/F3 与真实浏览器

F1：家具与帽由 `createSceneAssets(rigs)` 在mountStudio同步分配，位于root.render之前；
同步失败释放部分资产、root、renderer并forceContextLoss，再同步抛回useStudio。
useStudio在失败通道立即清理已加载rig并同步提交失败状态；Studio通过onError回传
layout camera校验和ready异常，先清理局部owner，不跨root重新throw。

原真实Chrome `ToonModel.prototype.shape` 注入仍使用 `champagne-rail` 与
`orange-hat-crown`。保留650ms及每资源dispose===1断言，另加入可见2D和逐owner断言：

| 故障          | 唯一资源 | 已加载角色owner | 结果                                    |
| ------------- | -------: | --------------: | --------------------------------------- |
| 家具中途      |       47 |   3，各释放一次 | canvas移除、2D可见、0未释放、0pageerror |
| 帽中途        |       70 |   3，各释放一次 | canvas移除、2D可见、0未释放、0pageerror |
| camera.lookAt |       77 |   3，各释放一次 | 同上，重复卸载仍恰一次                  |

新真实WebGL资源矩阵9/9：unmount、contextlost、finish、camera、ready、layout-camera、
late-success、late-failure、image-failure，资源数分别77/77/75/77/75/75/36/29/29，
所有观察资源和model owner均恰好释放一次。ready与layout-camera用真实mountStudio/R3F
验证回调；F1两构造错误另经真实SceneBackground/useStudio入口验证，未用同步mock替代。
错误日志和合成503保留，资源矩阵中的本地favicon404也保留；未把故障日志描述为零console。

F2：五镜头重新标定；wide/top保留三席脸、帽与HUD间距，近景目标位于中央说明外的
左右预留通道，逐透明像素行检查整个人物未被HUD遮挡。非目标角色在近景可出画或位于
侧HUD后方，近景验收对象明确为目标席。plane走低前景通道，不穿任意眼脸；
bomb、rocket、spring在侧方前景展示，六FX形状与资源机制保留。

离线合体只复制批准sanitized `real-final-live.json`，SHA256
`85102671b97e8eeeaa5b96cb683cffcb4ce040e6c66c9aaadedfe51a1b06ba26`；
没有读取原SQLite、manifest或累计ledger。真实元数据未经改名，映射为DeepSeek和两位Bot。
HUD仅从精确Git对象 `f5df7064dee54479ba5d64786f109a4fb7019ce0` 提取到仓外，
包括显示部件与原样arena HUD事实重建函数；Vite仅重定向其仓外相对导入，
各原始源码hash见 `hud-source.json`，未读HUD WIP、未合该提交、未修改arena/overlay。

Chrome真实WebGL2/ANGLE Vulkan SwiftShader，固定1920×1080 buffer、DPR1。
矩阵11/11、331个投影采样状态、154张截图，包含5图×7动作，7动作×5镜头×5相位，
6FX×5镜头×5相位，实际plane时段、1920及1024页面、乱席换帽、正反seek、跨重挂载。
矩阵0pageerror、0外部请求；观察的全部资源恰一次释放，预览renderer末态geometry/texture为0。
DPR2另验证新立绘同任务seek和固定buffer，PNG与DPR1相同；原DPR2关键断言未放宽。

已实看的可读接触表及原图：

- [五角色七动作](/tmp/visual-chibi-v2-ctx_912a88943ff3/characters-seven-actions.png)
- [五镜头与1024页面](/tmp/visual-chibi-v2-ctx_912a88943ff3/five-cameras-and-1024.png)
- [六FX多相位](/tmp/visual-chibi-v2-ctx_912a88943ff3/six-fx-multiple-phases.png)
- [plane五镜头投影框](/tmp/visual-chibi-v2-ctx_912a88943ff3/plane-five-cameras-bounds.png)
- [1920合体原图](/tmp/visual-chibi-v2-ctx_912a88943ff3/matrix-delivery/wide-1920.png)
  与[1024原图](/tmp/visual-chibi-v2-ctx_912a88943ff3/matrix-delivery/wide-1024.png)

## 验收与隔离

全部命令、输入、原失败、变更及资源证据位于
`/tmp/visual-chibi-v2-ctx_912a88943ff3/`。`commands.jsonl`记录完整argv/cwd/exit/elapsed/
日志SHA256；最终复跑还记录交付HEAD/tree及起始clean。`delivery.json`绑定源码、构建、
图片和全部接受结果；`matrix-delivery/matrix.json`保存脸/帽/不透明像素范围及局部FX bounds。

| 检查                    | 本线实际结果                                           |
| ----------------------- | ------------------------------------------------------ |
| 全前端                  | 51文件，539/539，原466+本线新73                        |
| scene                   | 14文件，138/138，原65+本线新73                         |
| 原7个scene测试          | 文件字节与mode/blob不变，原65项保持                    |
| typecheck/build         | exit0，构建输出只在本线仓外dist-final                  |
| gen:types -- --check    | exit0，三生成物逐字节不变                              |
| 原source-rules          | 38文件，400/40/88、无三目/显式any，零发现              |
| 参数补查                | 23个非测试TS文件，≤5，零发现                           |
| 原浏览器边界/重复资源   | 7/7与8/8，原PNG相等和650ms不变                         |
| F1/真实资源/新WebGL矩阵 | 3/3、9/9、11/11                                        |
| diff与报告格式          | diff --check为0，报告全篇Prettier3.10.1为0             |
| CREDITS                 | 原1457字节前缀不变；原全篇格式红保留，新增片段check为0 |

完整物理复制web依赖14030文件、venv14925文件、浏览器依赖385文件，非外部软/硬链接借用；
内部.bin链接仅指向本线副本。真正解释器、完整Python.framework及加载路径均私有，
sys.executable、sys._base_executable、stdlib、pydantic、editable与PYTHONPATH均指向本线。
实际dyld加载路径见 `interpreter-fixed.log`；系统原生动态库只读。HOME/TMP/cache/profile
独占，UV_NO_SYNC=1、UV_OFFLINE=1，无uv sync/install。projection测试实际生成本线
`web/node_modules/.cache/t28-projections-*`，没有借作者或main缓存。

主仓及所用作者/审查来源的依赖与editable共58096文件前后SHA/inode无变化，详见
`protection-final.json`；未读取或操作主仓/演示运行dist、8427/PID7471、原DB/ledger、
T31原证据或凭证。仅创建与收尾本线59875服务和独占Chrome。没有helper、付费模型/TTS、
main租约、main合入、push、PR或自动后续；音频等其他分支留协调者后续统一rebase。

## 冻结证明与保留的失败

下表均与基线逐字节且文件mode一致；`CharacterRig { scene, apply, dispose }`公开签名
逐字符相同。renderer/use-studio/Studio只承担本次已明确授权的F1闭包。

| 冻结文件（scene路径省略）            | mode   | 基线及交付共同blob                         |
| ------------------------------------ | ------ | ------------------------------------------ |
| vrm.ts                               | 100644 | `a72ce390f41e4922656c5171d713a22d0527e22c` |
| animation.ts                         | 100644 | `131162901bbb1ffeb29b7b0bde0e6ececef706f9` |
| SceneBackground.tsx                  | 100644 | `c5ef54c868d21a7a096e10c0ede6289f755f01bb` |
| Studio.test.tsx                      | 100644 | `e04c9a23303aa11c5a031ecdf8fc031b75707ec2` |
| animation.test.ts                    | 100644 | `778050276fff9b402a2df61b97f3d95d3ac1e029` |
| background.test.tsx                  | 100644 | `cc1bcc54a1c6341bb2643e5ac8aff276ff0dee85` |
| lifecycle.test.tsx                   | 100644 | `8ae81308ecb009a93d7a28befae697ce5a4578a7` |
| presentation.test.ts                 | 100644 | `a7675a9a062d3e38ad1440ba3d74c289e025fb37` |
| rigs.test.ts                         | 100644 | `d670f437f766c44a5ea0da5563fcb1eebab28a39` |
| vrm.test.ts                          | 100644 | `87945ac8abf46005ae0fa351eeaa0361cc508898` |
| web/src/stage/StagePage.tsx          | 100644 | `0c5679978c2a61b9e85a4c3491924b598332c5c4` |
| docs/05-interfaces.md                | 100644 | `ea323105d67697544ead25c632d2ba75e922e3a7` |
| docs/schemas/wire-v0.6.schema.json   | 100644 | `137892d7982033e800436e959c24f28a7af4bbed` |
| web/package-lock.json                | 100644 | `fab534c614050dcddde1bb2b719cb408c9f5ee68` |
| web/src/shared/types.ts              | 100644 | `469d97f144e8e5647fea2f556c775d3da67b4bf2` |
| web/src/shared/contract-samples.ts   | 100644 | `e5332acea07f23445cbc0a28aba8122f1ef13ee9` |
| web/src/shared/contracts.schema.json | 100644 | `846eea2b14f21779e8f7bf7f6d213adb7790fdfb` |

保留首次类型错误、行宽错误、仓外HUD导入失败、1024投影换算误判、冷启动F1 canvas
未及时移除的原红。后者由同步清理和flushSync失败提交修复；1024以实际letterbox canvas
原点换算，未放宽遮挡断言。实看曾发现bomb/spring被中央文字遮挡，已移到侧方前景。
五图头顶按像素注册后，Bot欢呼帽界曾以295.964px触发原296px下限，保留原阈值并调整
近景目标留量，原红 `full-r1.log`、中间矩阵和截图均未覆写。

仍未验：三项最终AI原图、正式VRM/VRMA素材、原生M系列GPU1080p/30fps、OBS、完整实局
录制、真实音频、AC-12/M5及正式生产挂载。此次工作完成后仍需协调者安排独立审查、
Gemini终审及之后统一rebase；本报告不代替这些后续放行。

## V2-F2 / P2 独立审后最小追加修复

原独立审针对精确 `103d69227b03559dbf264524bcbab081c277d462`，完整报告和回执为
`/tmp/review-chibi-v2-ctx_1706d2e9a228/review.md`、`receipt.json`。
F1与F3已由该审亲跑关闭；唯一产品阻塞是plane与中央牌型文字叠加，原11/11不能反证它。
作者复现相同 `composite.show(9450, 'wide', { synthetic: true })`：原飞机投影为
`[918.56045, 561.53343, 1001.43955, 600.66893]`，全部落在
`.hud-pattern` 的 `[720, 498, 1200, 619]` 内；仅隐藏文字时raw canvas严格不变。
本轮没有隐藏HUD或飞机，原独立反例和原红均保留。

唯一生产变更为 `effects.ts` 的plane演出位置：保留
`x = -4.2 + progress * 8.4`、0.52比例及原旋转，将高度/深度改为
`y = 6.82, z = -4.7`。飞机在底牌下沿123与记牌器上沿166之间的顶部空带飞过，
仍是同一个实际WebGL几何体，五镜头保持完整轮廓和横向飞行。
未改相机、角色、资产、shape、其它FX、HUD、协议、F1所有权或确定性时钟机制。

`chibi-layout.test.ts` 仅增加五个镜头用例，原文件全部断言保留。
同输入在103d生产源码下新增5项全红、旧10项仍绿；修复后15项全绿。
每镜头202个相位检查实际shape投影、中央文字区、完整buffer边界、最小可见宽度、
飞行跨度，以及三席七动作五相位的脸/帽/完整立绘矩形，包含近景非目标席。
顶部安全边界使用实际底牌和记牌器区域；没有镜像新位置常量作为期望。

本轮仓外证据根目录为 `/tmp/visual-chibi-v2-f2-ctx_ee9f24a77074/`。
`delivery.json` 绑定本追加提交的精确SHA/tree、clean、完整argv/cwd/exit/elapsed/hash、
最小diff、源码/构建及保护指纹。原539+新增5和scene138+新增5分别为544与143项，
原7文件65项另跑；typecheck、仓外build、三产物gen check、400/40/5/88及无三目/
显式any规则、报告whole Prettier3.10.1与diff均由最终绑定命令记录。
旧539项的文件/断言与三生成物逐字节保护；测试文件只追加本段新用例。

`matrix-f2/matrix.json` 为本轮原11项、331状态的重新执行，原PNG相等、650ms及
重挂载/DPR2断言不放宽；另对331状态的全部三席face逐一计算FX交集。
`plane-final/proof.json` 与 `plane-built-final/proof.json` 分别记录开发入口与
最终仓外构建合体的五镜头23相位、1920/1024、正常9450中段，以及正反seek/
跨重挂载/DPR2严格raw PNG比较。它们检查所有三席脸/帽、目标完整轮廓及实际
中央文字、手牌、侧HUD、字幕、记牌器、底牌、时钟等DOM矩形，未改变HUD布局。
批准HUD仍只来自f5df7064精确对象，离线输入仍为批准sanitized副本；源码hash逐项核对。
最终构建合体是仓外验收组合，不代表已正式合入HUD或升级线上演示。

F1、F3及9资源矩阵、原7/8边界的无关故障结果明确复用103d独立亲跑证据，
没有冒称在新SHA再次执行这些故障。`frozen.json` 证明除plane分支外所有相关生产blob
及原测试mode/blob冻结；受影响的视觉、seek、重挂载与DPR2按新源码重新执行。
旧canonical路径在上文机械改为已冻结的matrix-delivery；matrix-final命名碰撞历史
与原18像素红、原失败文件均原样保留，未更改旧数字或将旧截图计作本次修复证明。

全页原18像素红仍是保留诊断：独立审重现15点徽章圆角、DOM/样式相等、raw WebGL为0、
纯HUD14点；整数y和直角控制均为0，支持分数像素圆角栅格化路径的非阻塞定位。
没有外推Chrome内部机制或笼统归因抖动，原另外3个背景点最大差3未重现，具体机制仍未知。
整页精确比较原exit1保留；未改HUD圆角、像素容差或删除原红。

候选路径额外全HUD检查曾发现top前段碰底牌下沿123，原失败留存后将路径调整至最终位置；
仓外构建配置也保留addons别名与/tmp真实路径的原失败及修正。所有这些是本轮真实输入，
不覆盖旧审或旧作者证据；最终接受结果由delivery索引区分。
继续使用本线物理私有web依赖；原私有Python.framework/venv再次物理复制至本轮目录，
重定位解释器与扩展native依赖，额外私有复制重定位Node及其Homebrew动态依赖，dyld留证。
HOME/TMP/cache/profile独占，UV_NO_SYNC/OFFLINE、
PYTHONPATH指向自身src，旧Python证据目录禁止写pyc；projection仍写自身node_modules/.cache。
仅收尾本轮自有59975/59976服务，不操作8427/PID7471或他人服务。
三张矢量占位仍按主人批准保留待最终同规格PNG；不新增生成、付费API、helper、main合入、
rebase、PR、push或自动后续。此提交只交原审精确SHA复验，通过后再送Gemini整卡终审，
不授Done/main或正式演示升级。

## 两审、架构终审与串行合入收口

原完整39路径独立审归属为 /tmp/review-chibi-v2-ctx_1706d2e9a228/review.md 及其receipt，
后续精确5a的3路径定向复验归属为 /tmp/review-chibi-f2-ctx_a09ce18c3ca9/review.md 及receipt；
后者明确承接前者完整审查，不冒称重做39路径。两审已关闭F1/F2/F3，新增5项旧红→新绿、
233帧严格PNG/矩阵和初始1024/实际ArenaTable对照的亲跑归属仍以原审记录的103d/5a为准。
Gemini对 msg_ed9cc6c66e41 的整卡源码终审针对精确
5a44419c618f32e92017a7776161ee5165719738 / tree96c6cc866bce743658c2988211bdc88f7ab63e52，
累计39路径通过，并批准本卡先于事项71串行合main；该架构源码审不冒称架构亲跑门禁。
授权与冻结门槛见 /Users/lefthand/.orca/bots/bot/visual-chibi-v2-final-review-request.md。

本轮以真实main clean e3e7d82efc9e5ef2d38aa53cb33737296d57de20为基线，正常等价rebase
原103d692和5a44419两笔，代码tip为 18dc72ec3063b6567ddbe8f1e0f79b00374bd09d。
range-diff两等号、逐笔raw patch和patch-id完全相同，原对象/原失败另存bundle和仓外证据。
37个scene批准路径与CREDITS共38个mode/blob、其余原scene文件、上游64/66/70/S1及报告
均受保护；不改代码、测试、fixture、PNG/SVG、原CREDITS或三生成物。

本追加在合前唯一文档收口提交中冻结，PROGRESS只有唯一新增事实行；本段不预写尚未执行的
ff-only成功，也不自引用最终文档提交SHA。合前最终分支与合后真实main的698全前端、
typecheck、仓外生产build、gen三字节、38源文件/23生产参数及CSS规则、格式、diff、
blob/旧前缀/依赖/dist保护、双clean，以及实际main生产bundle的1920/1024人物/plane/
真实2D fallback烟验，均以 /tmp/visual-chibi-v2-merge-ctx_415b8c92afa4/receipt.md 和
receipt.json 的真实argv/cwd/exit/elapsed/hash、merge stdout、最终actualmain精确SHA/tree
与实际合入事实为准；若任一门禁失败，保留原日志和当时main事实，不宣称成功。

原F1 shape故障/9资源矩阵、角色5×7动作、五镜头/plane/strictPNG/DPR结果在生产消费blob
不变证明下诚实复用精确103d/5a独立证据，本轮只亲跑上述双侧门禁和合后最小生产烟验。
旧18/15像素全页精确红、另3个未重现背景点、原漏stage.css壳的6处交集红及纠偏归属，
连同原CREDITS/PROGRESS whole格式红均保留；不能以clean掩盖历史或说旧错误壳原本已绿。
新生产烟验使用实际既有消费容器及最终构建，不使用旧漏依赖壳或临时定位style。

仍为二原图、三项主人批准的矢量占位，待最终同规格PNG正常重构建替换；不冒称SDK接入。
此次仅本卡模块串行合入，不升级8427或现行webdist，不覆盖完整reader/音频/新局1800/
在线状态浮层联合验收；事项71合入后仍由协调者统一验证。唯一main/本报告/PROGRESS
写权只在本任务回执完成后明确归还协调者，不自动转授或接71/76，不授最终演示升级。

## 事项77：三位正式 AI 精绘立绘零代码热替换（2026-11-30）

以 clean main `e44e4558c5a70946b6dff03be8df9023d1d0a37e` 为基线，按主人批准
只替换 Claude、Gemini、Bot 三张 512×512 RGBA 正式 AI 原创透明 PNG。
源目录为 `/Users/lefthand/.gemini/antigravity-cli/brain/` 下
`d70e6167-78fc-4d51-b6c7-bce680ef86f8/scratch/chibi-final/`。
三张源件尺寸、RGBA 模式及 alpha 0–255 均已核对；复制目标与批准源件逐字节相等。

| PNG          | 字节数 | 精确 SHA256                                                        |
| ------------ | -----: | ------------------------------------------------------------------ |
| `claude.png` | 182577 | `2e70e62bcc9783969b31af8b40143bce05e770c32ced253b312f7f23ffccfff4` |
| `gemini.png` | 249378 | `961fb9c98986cd5aa4b944fa6a52cae513eff8fae2dc78aab052cdbea25df401` |
| `bot.png`    | 201021 | `b65b5c6420cd9d0f7b528c627e263ead59286906aef78f20dc876e262d49b776` |

DeepSeek、OpenAI 两张原图及 `src/*.svg` 历史占位存档不动，全员五位正式立绘齐备。
仅三 PNG、CREDITS 本段说明、报告本段及 PROGRESS 唯一事实行共六路径获准改动；
全部代码、测试、依赖锁、三生成物、后端与仓内旧 `web/dist` 均保持。
原报告的占位状态、既有验收归属及历史失败作为当时记录保留；立绘外观不代表 SDK 接入。

本轮门禁记录由 `/tmp/pkddz-final-5chibi-receipt/receipt.md`、`commands.jsonl`
及原始日志绑定最终提交与实际 main 的 SHA/tree，避免报告自引用或预写尚未执行的成功。
分支提交后执行全前端 `npm test -- --run`（要求 787 通过）、`typecheck`、
`gen:types -- --check`、source-rules、`git diff --check`、本报告整篇 Prettier，
以及 PROGRESS 新行片段 Prettier 3.10.1（`ignored: false`）与六路径外零差异核验。
分支生产包仅输出 `/tmp/pkddz-final-5chibi-dist`；确认 main 仍为上述 clean 基线后
只用 `merge --ff-only` 合入，再在实际 main 复跑同套门禁，生产包仅输出
`/tmp/pkddz-final-5chibi-dist-main`，两份包必须逐文件逐字节相等。

合后轻量真实 Chrome 烟验只使用自有临时端口和实际 main 外置生产包，检查三张新 PNG
均 HTTP 200、正常解码渲染、零 pageerror 并保存截图；结果与自有服务关闭证明记在上述回执。
本轮不读取主仓 `.env`、不触原数据库或账本、不启动常驻 8427；生产包交协调者刷新预览。
唯一串行 main 写租约在实际双侧验收与临时服务收尾完成后通过仓外回执明确归还协调者。
