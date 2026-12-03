# 离线手工预览与样本生成

在仓库根执行 `npm --prefix web run dev`，再打开下列路径。各入口使用合成或已记录的公开样本；预览源码不由生产入口导入。自动测试、共用测试辅助与 JSON/WAV 输入位于 `web/tests/`，关键生产媒体仍保留在 `web/src/stage/{audio,scene}/assets/`。

| 领域 | 浏览器入口 | 用途 |
| --- | --- | --- |
| 欢乐牌桌 | `/happy-preview.html` | 欢乐布局、出牌、叫抢、故障与恢复场景 |
| Arena | `/fixtures/arena/roster.html` | 离线选席、角色与日志监控 |
| Showmatch | `/fixtures/showmatch/acceptance.html` | 叫抢与出牌双阶段验收 |
| HUD | `/fixtures/table/overlay/hud-fixture.html` | HUD 隔离场景 |
| 戏剧效果 | `/fixtures/table/overlay/drama.html` | 公共牌桌戏剧提示 |
| 导演同步 | `/fixtures/table/overlay/director-harness.html` | 专业舞台同步消息 harness |
| 音频 | `/fixtures/audio/smoke.html` | 本地语音、播放控制与音效 |
| 舞台 | `/fixtures/stage/smoke.html` | 场景、镜头与生命周期 |
| 立绘 | `/fixtures/stage/chibi.html`、`/fixtures/stage/chibi-preview.html` | 立绘与动画预览 |

音频 smoke 保留 `/media/audio/fixture-voice.wav` 的本地媒体接口约定。手工试播时，用隔离媒体服务将该接口映射至 `web/tests/audio/fixtures/fixture-voice.wav`；普通 Vite 静态预览不会提供此媒体接口。

生成器均从仓库根运行，使用已安装完整依赖的 Python 环境：

```sh
PYTHONPATH=src:. python web/fixtures/director/prepare.py
PYTHONPATH=src:. python web/fixtures/director/prepare_prefixes.py
PYTHONPATH=src:.:tests/show python web/fixtures/timeline/export_samples.py
```

导演生成器写入 `web/tests/director/fixtures/{bot-replay,public-prefixes-more}.json`，时间轴生成器写入 `web/tests/timeline/fixtures/backend-samples.json`。其余冻结样本随自动测试一起维护；生成后核对 diff，再运行对应测试。

导演协议桩只服务公开样本与单次覆盖发布：从仓库根设置一次性 `T30_FIXTURE_TOKEN` 后运行 `node web/fixtures/director/serve.mjs`，访问其输出的本地 URL。协议证据输出由 `T30_EVIDENCE_DIR` 指定，默认写入临时目录；该协议桩独立于生产服务。
