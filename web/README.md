# PKDDZ 前端开发

React、TypeScript、Vite 与 R3F 前端；已实现欢乐经典/叫抢、只读大屏、
导演编辑/同步和专业舞台。完整启动使用 [仓库 README](../README.md)，
领域和依赖规则见 [ARCHITECTURE](../docs/ARCHITECTURE.md)。

## 目录

| 路径 | 内容 |
| --- | --- |
| `src/pages/` | 路由与页面组装 |
| `src/arena/`、`src/showmatch/` | 经典/叫抢会话及展示状态 |
| `src/controls/`、`src/audit/` | 开局/设置、日志/inspection |
| `src/table/` | 欢乐牌桌、牌、叫抢、叠层与播出 |
| `src/director/` | 导演会话、编辑与预览 |
| `src/stage/` | 3D 场景、立绘、镜头与资源生命周期 |
| `src/audio/` | 音频 transport、人声、叫抢和 BGM |
| `src/api/`、`src/timeline/`、`src/shared/` | 网络、纯求值、生成契约与基础工具 |
| `tests/` | 按领域镜像的 Vitest、辅助代码、JSON/WAV 输入 |
| `fixtures/` | 独立 HTML/脚本的离线手工场景与样本生成器 |
| `scripts/` | 后端契约导出、类型生成与投影检查 |

关键生产媒体仍在 `src/stage/{audio,scene}/assets/` 与 `src/assets/`，
不会因测试迁移删除；许可边界见 [CREDITS](../assets/CREDITS.md)。

## 常用命令

从仓库根执行，先按 README 安装 Python extras 和 npm 依赖：

```bash
npm --prefix web ci
npm --prefix web run typecheck
npm --prefix web test -- --run
npm --prefix web run gen:types -- --check
node web/scripts/check-projections.mjs
npm --prefix web run build
npm --prefix web run dev
```

Vite 开发服务只绑定 loopback；独立启动不会自动提供生产后端 API。
完整交互使用本机服务；纯离线 UI 场景见 [fixtures 指南](fixtures/README.md)。
`/stage?render=1` 供显式渲染流程使用，确定性 seek 与实时播放分开。

## 类型生成与边界

`scripts/export_contracts.py` 只读导出真实后端 Event、RefereeView、showmatch 类型，
并从 [接口规范](../docs/reference/interfaces.md) 取得完整样本。
[wire v0.6](../docs/schemas/wire-v0.6.schema.json) 是冻结机器源，
生成器不会在文件缺失时回退到猜测类型。

`gen:types` 同步生成 `src/shared/types.ts`、`contracts.schema.json`、
`contract-samples.ts`；`-- --check` 逐字比较，`-- --out-dir <目录>` 可写隔离输出。
Pydantic 的 JsonValue 别名经真实注解确认后引用冻结递归定义，不降成 any。
类型编译所需投影与原始 Schema 验证分开，保留原始 2020-12 约束。
生成样本用于契约校验，不作为页面伪实时状态。

导入边界由 `tests/architecture/import-boundaries.ts` 强制：
shared 不依赖 feature，timeline 不依赖其他 feature，
api 不依赖 pages/controls/table/director/stage，下层不反向导入 pages。
本地导入必须留在 src 内，文件 URL、盘符和路径穿越不允许。
测试及手工 fixture 不从生产入口导入。

不要在 URL、前端持久状态或 console 中保存 referee token。
浏览器音频默认静音，seek/暂停/切局须清理旧播放；3D 资源也需显式释放。
真实 VRM/录制能力与外部工具是 opt-in，合成测试不代表实际录制验收。
