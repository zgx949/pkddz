# PKDDZ 前端

本机 Node/npm 的轻量演出入口。`/director` 是导演工作台占位页；`/stage` 是独立的
1920 × 1080 逻辑画布，按窗口等比缩放并留黑边。舞台没有控制控件。
`/stage?render=1` 可识别渲染模式，目前不推进时间；确定性 seek 由后续 T-29 接入。

在仓库根目录执行：

```sh
npm --prefix web ci
npm --prefix web run gen:types
npm --prefix web run typecheck
npm --prefix web run test -- --run src/shared src/routes
npm --prefix web run build
npm --prefix web run dev
```

开发服务默认只绑定 `127.0.0.1:5173`。此卡未建立 HTTP/WS 连接，页面明确显示未接入
与未载入状态。尚无回放、导演工具、牌桌叠层、3D 或角色资源。

类型只来源于后端与批准契约：

- `scripts/export_contracts.py` 经 `uv run python` 只读调用真实公开 `engine.Event`，
  用 Pydantic 验证模式导出 JSON Schema，与权威文件中的真实 10 类联合和 32 个定义逐项比对；
  同时保留批准的必需 `type` 标签约束。JSON 样本来自真实模型序列化。
- RefereeView 从公开 `build_referee_view` 的真实返回注解导出，不另写一份裁判模型。
- `docs/schemas/wire-v0.6.schema.json` 是 Q-020 冻结的唯一机器源；生成器不在文件缺失时
  回退到猜测模型。该文件由中央文档写者拥有。
- `gen:types` 合并真实源，交给 `json-schema-to-typescript` 生成
  `src/shared/types.ts`，同时保存完整合并 Schema 与后端/05 完整示例。
  Pydantic 的 `prefixItems` 仅在编译类型时转换为 draft-07 元组；长度上限封闭三元组。
  对 `allOf` 中的 enum/not 排除约束，按真实被引用枚举求差集，避免编译库误读非 PASS Move。
  验证仍使用原始 2020-12 Schema。
- `gen:types -- --check` 只比对已提交产物；`gen:types -- --out-dir <目录>` 输出到指定目录。
  测试会临时生成两次，并逐字比对这三份已提交产物。

T09 返回注解中的 `pydantic.JsonValue` 会被当前 Pydantic 导出为空 `{}`（复核信息 I1）。
Python 通过实际 TypedDict 注解确认别名身份；生成器仅把这个已确认的空别名解析到
权威 Q020 递归 `JsonValue`，不覆盖其他定义，也不降成 `unknown` / `any`。
生成 Schema 的注释记录权威文件 SHA256 和别名出现字段，便于审查。

`contract-samples.ts` 是自动生成的验证输入：真实 Pydantic 模型序列化、真实 T09 投影、
05 中完整与零时长 overlay 示例。它以 `satisfies` 接受 TypeScript 检查，并由 Ajv 校验
字段约束；这些样本不作为页面的伪实时数据。样本中的两条独立事件用于 wire 结构验证，
不是一条完整对局事件流。

后续接入：T-29 使用生成的 `Timeline`/`Clip`；T-30 负责导演数据与工具；T-31 负责
叠层和同步；T-32 再引入 Three/R3F/VRM。鉴权与服务地址仍由各自集成卡处理，
不要把裁判凭证放到 URL 或持久化前端状态。
