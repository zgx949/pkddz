# T-33：同源舞台 OBS 场景与成品规格检查

本指南对应 `04` T-33、`02` AC-12 / FR-DIR-05 / FR-STG-01、`05` §4.3。
当前交付为离线准备：指南、纯 JSON 校验与 opt-in 本机 ffprobe 边界。
**未操作真实 OBS，未录制整局，未通过 AC-12。** 合成短媒体只证明探测兼容。
机器规格通过后，仍须实际 OBS 连续录一整局并人工通看。

## 1. 本机服务与安全凭证（C 合入后烟验）

阶段 2C 的 `pkddz serve` 命令与清单机制已合入当前主干。
真实录制前仍须以实际可信 manifest 核对、烟验；本指南未执行真实 OBS 录制或 AC-12 验收。
本卡不提供猜测字段的完整可跑 manifest。路径与端口示例均由操作者替换。

在仓库根目录，用 C 交付的 manifest 启动；凭证来源必须二选一：

```sh
uv run pkddz serve path/to/manifest.yaml \
  --referee-token-file path/to/referee-token.txt --port 8765
```

或使用主人已安全配置的本机环境变量，仅传变量名：

```sh
uv run pkddz serve path/to/manifest.yaml \
  --referee-token-env PKDDZ_REFEREE_TOKEN --port 8765
```

不要在终端命令、URL、日志或录屏里写 token 明文，不展示凭证文件内容。
凭证文件 strip 后须通过 `RefereeAuth` 校验；两种来源互斥。
服务不自动加载 `.env` 或 LLM key；本步骤不需要读取真实 `.env` 或调用模型。
默认不会自动推进 DEALT；确需开始时使用导演控制，或由操作者显式加 `--start-games`。
本卡不启动现有服务、不占用 C 或原 T-31 的端口。

manifest 是可信 YAML/JSON，重复键、未知字段应拒绝；相对路径基于 manifest 所在目录。
只用 `127.0.0.1` / `::1` / `localhost`，端口为严格整数 1..65535。
数据库须已存在且为当前 Schema 的单链接 SQLite；`web_dist` 已有 `index.html` / `assets`，
覆盖与音频目录已存在且不是 symlink。赛道、完整三席与本地 TTS 配置遵 C 的最终 Schema。
录制前先用确定性 bot 回放和合成凭证烟验；本指南不授权真实模型调用。

服务就绪后，浏览器打开 `http://127.0.0.1:8765/director`，在本地导演台输入裁判凭证。
另开 `http://127.0.0.1:8765/stage` 核对画面。
两页必须是**相同 scheme、hostname、port**；不能把 `localhost` 与 `127.0.0.1` 混用。
导演台负责播放、暂停、跳转、倍速和镜头；舞台只接收同步状态、无控制按钮。
导演认证经现有 HTTP Bearer / WS 子协议传递，绝不加在 query。
本机 stage 是匿名只读连接，无须也不应携带裁判 token。

## 2. OBS 场景与画布

以下为待授权后由操作者执行的配置步骤，本卡没有代操作 OBS。

1. 新建独立场景集合，例如 `pkddz-local`，场景 `比赛舞台`。
2. 设置 → 视频：基础画布与输出均为 **1920×1080**，常用 FPS 为 **30**，不缩放输出。
3. 添加 Browser Source，关闭“本地文件”，URL 仅为
   `http://127.0.0.1:8765/stage`；宽 1920、高 1080，启用自定义帧率 30。
   不用 `/director`、桌面捕获或包含地址栏的窗口捕获。
4. 源变换归零并填满画布，锁定源，核对无裁切、拉伸、滚动条、鼠标与调试面板。
   `/stage` 是真实固定 1920×1080 无控件舞台，不能靠遮盖按钮冒充无控件。
5. 关闭“不可见时关闭源”和“场景激活时刷新”，避免场景切回时重载丢失同步或音频。
   导演台保留在独立浏览器窗口或另一屏，不进入任何录制源。

这些 Browser Source 属性见 [OBS 官方说明](https://obsproject.com/kb/browser-source)。
OBS Browser Source 是独立浏览器上下文，不能假定它共享普通浏览器的 storage 或登录态。
须实际确认 OBS 画面能收到导演端同源/WS 同步；不能用导演台截图替代这一检查。
不要通过给 stage URL 添加 token 来修复同步失败。

## 3. 音轨、镜头与解说场景

在 OBS 混音器中将舞台浏览器音频纳入输出（若版本提供“通过 OBS 控制音频”则启用），
确认角色报牌/TTS 实际有电平；用耳机监听，避免回授或重复捕获桌面声音。
麦克风是独立源，录前试听字幕、台词与声音是否对齐。
高级音频属性把舞台音频和解说麦克风都勾到**轨道 1 总混音**；录制输出也启用轨道 1。
可把舞台与麦克风另分轨 2/3，但成品至少含一条可正常播放的总混音轨。
有音轨元数据不能证明有可听声音，静音和削波仍须试听。

可用 MKV 连续录制后通过 OBS 重新封装为 MP4，最终文件统一为
`data/exports/sample.mp4`；保留原始录制，勿覆盖已有样片。
OBS 的分轨与 MKV→MP4 建议见
[官方录制指南](https://obsproject.com/kb/advanced-recording-guide-and-multi-track-audio)。

镜头切换由独立导演台执行：先全景，再牌桌/角色特写，回到全景，核对舞台实时同步。
如需 OBS `暂停解说` / `结算` 场景，使用“添加现有源”复用同一个 stage Browser Source，
保持舞台可见并保留轨道 1，不重新加载另一个不同步的浏览器源。
可用短淡入淡出场景过渡；转场时也不得出现导演、密钥、桌面或调试控件。
暂停的是导演播放头，**OBS 连续录制不停**：暂停后解说，随后恢复 1× 播放；
不要把 OBS 的“暂停录制”当作暂停解说，否则成品会缺少这段内容。

## 4. 整局录制及人工验收（尚未执行）

实际 OBS 操作、整局录制需另获授权。获准后先确认从发牌前起点开始，整局连续录制：

- 开始录制后从导演台播放完整一局，包含发牌、出牌与胜负结算。
- 至少一次全景/特写切换、一次暂停解说再恢复，结算画面留足可读时间再停止。
- 独立记录录制预期总时长：实际播放墙钟时长 + 解说暂停 + 开头/结算留白。
  此声明不能直接抄 ffprobe 的待验 duration；若用了倍速应据实际墙钟重新计算。
- 全片通看并试听，核对切镜头、解说、结算、字幕起止、语音、音画同步；
  无控制按钮、凭证、地址栏或桌面入镜，无明显掉帧/卡顿、黑屏或缺尾。
- 核对 OBS 统计中的渲染/编码丢帧与视觉连续性；即便 MP4 是恒定帧率，也可能重复旧帧。
  自动元数据检查无法识别这种掉帧，不能替代本项。

验收记录保存 OBS/系统版本、场景参数、输入局标识、媒体 SHA-256、预期时长与容差、
人工通看者/时间及结果。真实 OBS 来源、无明显掉帧和完整一局均有证据后，
才可由独立复核者判断 AC-12；本卡作者自测不能替代独立复核与架构终审。

## 5. ffprobe 与机器规格

在文件存在后从仓库根目录运行基础探测（对应 `04` 原命令，**不足以确认恒定帧率**）：

```sh
ffprobe -v error \
  -show_entries stream=codec_type,width,height,r_frame_rate \
  -show_entries format=duration -of json data/exports/sample.mp4
```

严格检查需要遍历全片帧证据，不能加 `-read_intervals` 或只抽前几秒。
以下命令保留全部流（音轨仍须计数），输出路径由操作者放到自己的临时目录：

```sh
ffprobe -v error -show_streams -show_format -show_frames -count_frames \
  -show_entries 'stream=index,codec_type,width,height,r_frame_rate,avg_frame_rate,time_base,nb_read_frames:format=duration:frame=media_type,stream_index,best_effort_timestamp,duration,pkt_duration' \
  -of json -i data/exports/sample.mp4 > /tmp/pkddz-probe-unique.json
```

`-show_entries` / `-show_frames` / `-count_frames` 的含义见
[FFmpeg 官方 ffprobe 手册](https://ffmpeg.org/ffprobe.html#Main-options)。
命令仅供可信本机媒体；人工运行的 stderr 可能含路径，不应截屏或复制敏感日志。
程序入口使用异步 argv，无 shell，捕获并丢弃 stderr，固定领域错误不携带路径或原异常。

纯入口为 `pkddz.show.recording_check.parse_recording_probe(json_text, expectation)`；
显式 IO 入口为 `pkddz.server.recording_io.check_recording(request)`，调用示意：

```python
import asyncio
from pathlib import Path

from pkddz.server import recording_io
from pkddz.show import recording_check

# 900 秒仅示意；替换为独立记录的完整录制时长，容差须小于该时长。
expectation = recording_check.RecordingExpectation(900.0, 2.0)
request = recording_io.ProbeRequest(Path("data/exports/sample.mp4"), expectation)
metadata = asyncio.run(recording_io.check_recording(request))
```

不新增 CLI 子命令或根包导出。校验要求恰有一个 1920×1080 视频流、至少一个音轨、
有限正容器时长且在声明容差内；多音轨可接受，多视频流因歧义拒绝。
有理数用精确分数解析：平均帧率距 30/1 至多 0.001fps，推测的基准帧率允许
30 的整数倍（至多 240），但最终由**全片逐帧**确认 1/30 秒节拍。
相邻间隔、相对首帧累计偏差及每帧 duration 都至多允许一个 time_base tick 的量化误差；
时基精度不得粗于 1ms。帧计数必须完整一致，帧跨度与容器时长最多差 0.25 秒。
29.97fps、VFR、缺帧证据、NaN/Inf、零分母或布尔冒充数字均拒绝。
这不识别编码器用重复画面补齐 30fps 的视觉卡顿，也不证明音频可听或同步。

保守范围：时长最多 6 小时，时长容差 0..60 秒且小于声明时长，JSON/stdout 最多 128MiB，
默认探测超时 120 秒，可显式配置正有限值至多 3600 秒。
超出范围明确失败，不得裁掉尾部证据、放宽断言或将失败当作 AC-12 通过。
