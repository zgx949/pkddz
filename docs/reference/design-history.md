# 设计沿革

原方案 R1～R7 的现行结论如下，具体字段及参数仍以接口规范为准。

| 裁决 | 保留的设计结论 |
| --- | --- |
| R1 | core 自研纯函数规则；DouZero Apache-2.0 快照只作测试 oracle，规则差异显式配置 |
| R2 | 合法动作固定排序且不暗示优劣；允许直接提交牌面字符串，服务端验证并返回结构化拒绝原因 |
| R3 | 按牌组 bootstrap 给出均分 95% 置信区间；有限样本不夸大结论，正式规模由预算决定 |
| R4 | 舞台状态由 timeline 与时间纯求值，OBS 与确定性离线渲染分属显式外部工具流程 |
| R5 | 分阶段交付；MCP/外部客户端、真实资源、录制和离线渲染分别报告验证边界 |
| R6 | TTS 可插拔，导入 WAV、本地 say 与云提供方分离，不能绑定某个系统或云服务 |
| R7 | 判罚、责任分、平台故障和完整牌组六局计分分开；查询、提交与时间预算分别可见 |

牌组带哈希固化，提示词版本与模型推理参数随局记录；换提示词须可追溯。
每回合推送本人完整观测；公开出牌理由不等于内部思维链，也不进入对手私有观测。
角色素材需核验版权；默认合成资源与真实 VRM/录制验收分开。

当前职责与调用链以 [ARCHITECTURE](../ARCHITECTURE.md) 为准，
FR/NFR/AC 编号保留在 [需求](requirements.md)，
字段和机器协议由 [接口](interfaces.md) 与 [wire schema](../schemas/wire-v0.6.schema.json) 定义。
开发规则、环境与 PR 要求见 [贡献指南](../../CONTRIBUTING.md)；
预算、冻结协议和故障恢复结论见 [decisions](decisions.md)。

原 `01-architecture-review.md`、`03-architecture.md`、`04-implementation-plan.md`
属于初版评审、架构和任务分解过程，完整正文保留于 Git 历史。
T-00～T-37 等任务编号仍可通过 [PROGRESS](../PROGRESS.md) 和 [QUESTIONS](../QUESTIONS.md) 追踪。
旧计划的“后续实现”、旧目录树或历史通过数不作为当前能力说明。
运行、测试或生成器均不读取这些旧过程文件。
