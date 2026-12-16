# KARail Harness 能力与验收范围

产品入口为本机聊天与滚动工作区。Web 经 DispatchService 登记、查询和控制任务。Heavy、滚动与人工核验分别使用原生 LangGraph 图。生产后端直接装配 DispatchStages，兼容同步库接口供显式调用方使用。

| 模块 | 实现 | 本机实测 |
|---|---|---|
| 运行时 | DispatchService、TaskStore、工作区锁、后台命令及事件台账。任务按工作区串行。 | HTTP 任务控制、重启前队列核对、显式停止、确认与后台命令回执。 |
| 工具 | ToolRuntime 提供参数、结果与执行事件边界。LangChain core 适配五个只读工具。MCP 通过 stdio 开放这五项及两个检索工具。 | 七项 MCP 工具实际调用、非法参数、未开放工具、跨进程有效图版本和服务级事件读回。 |
| 记忆 | 会话历史、当前输入及工作区版本、确认经验及知识参考。经验和有效图同事务，检索返回来源。 | 实际混合检索、会话与任务归属、当前事实优先及确认幂等。 |
| 模型与输出 | 阶段适配器、tokenizer 预算、模型事件。L4 以程序约束及 PolicyEngine 准入，摘要有事实检查及程序事实回退。 | 真实 Heavy、Light、L2 纠正与 L4 负例。 |
| 编排 | LangGraph 组织 Heavy 的 L1 → 快照 → L2 → L3 → L4 与反馈回路。滚动和人工核验有各自的图与执行身份。 | 八处 Heavy 进程退出、检查点续接、显式人工等待、一次提交、两种滚动检查点格式及内联恢复。 |

本机验收使用当前运行数据和项目约束。现场基准准入、企业授权、内网部署、事故时长预测与 Portfolio 资格复核各有独立边界。详见[本机验收](HARNESS_FINAL_ACCEPTANCE_20261109.md)及[已确认设计](HARNESS_DESIGN_DECISIONS.md)。

## 人在环工作台

聊天和滚动共用 web/static/dispatch_tasks.js。列表的 view=workbench 提供任务 ID，单任务 workbench 返回任务修订号、事件游标、命令摘要、可用操作和人工提示。诊断、候选、用量、工具、记忆和时刻表按需读取。前端提交用户选择，命令接口按当前归属、版本、摘要、检查点和工作区重新验证。

- 运行中纠正保留输入历史，登记停止后等待旧执行退出，再处理新输入版本。
- 自动流程耗尽后展示后端交接诊断，可提交完整结构化时刻表核验。
- 恢复按后端摘要与节点继续，冷队列核对使用当前服务令牌。
- 核验通过后须明确确认，已提交任务可查看历史。检查点回执待补记时提供独立动作。

操作与字段见[Web 模块](../web/README.md)及[HTTP 与领域接口](INTERFACE_CONTRACTS.md)。工作台收敛后的回归、真实 Edge、HTTP 和 MCP 结果见[本轮复测](validation/workbench_consolidation_20261109/summary.json)。早期阶段材料及收据保存在[决策记录](HARNESS_DESIGN_DECISIONS.md)和 validation/。
