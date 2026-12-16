# 产品文档索引

## 当前实现

| 文档 | 用途 |
|---|---|
| [架构与资产](ARCHITECTURE_AND_ASSETS.md) | 产品分层、代码归属、运行资产及清理边界 |
| [会话、存储与事故建模](ARCHITECTURE_AND_ASSETS.md#会话存储与事故建模) | 轮次事务、任务库依赖和 L1 分工 |
| [后续优化顺序](ARCHITECTURE_AND_ASSETS.md#后续架构优化顺序) | 按收益与风险排序的架构建议和验收条件 |
| [调度请求链路](ARCHITECTURE_AND_ASSETS.md#2026-12-14-调度请求链路) | 事故字段、会话原文、SSE 终态和求解器参数 |
| [跨模块复核](ARCHITECTURE_AND_ASSETS.md#2026-12-14-跨模块复核) | 聊天停止、工具定义、滚动快照和指标对照 |
| [2026-12-14 产品维护](ARCHITECTURE_AND_ASSETS.md#2026-12-14-产品维护) | 求解、数据、检索、工作台和回归结果 |
| [Harness 能力](HARNESS_CAPABILITIES.md) | 五个模块、LangGraph、MCP 和人在环 |
| [Web 与工作台](../web/README.md) | 前后端职责、路由及用户操作 |
| [本机启动](STARTUP.md) | 解释器、服务地址、健康状态及中断 |
| [领域与 HTTP 接口](INTERFACE_CONTRACTS.md) | 输入输出、字段单位与失败语义 |
| [本机真实验收](HARNESS_FINAL_ACCEPTANCE_20261109.md) | 验收基线、测试方案、结果及适用范围 |
| [工作台收敛复测](validation/workbench_consolidation_20261109/summary.json) | 当前源码、清理记录、真实 HTTP／Edge／MCP 及回归 |
| [设计决策](HARNESS_DESIGN_DECISIONS.md) | 已确认需求、暂定事项和历次变更 |

## 模块说明

- 编排与领域计算见[工作流](LLM_AGENT_WORKFLOW.md)、[网络快照](NETWORK_SNAPSHOT.md)、[滚动调度](ROLLING_HORIZON_SCHEDULER.md)和 [L4 与 PolicyEngine](POLICY_ENGINE_AND_L4.md)。
- 人在环和状态维护见[人工控制](HARNESS_HUMAN_CONTROL.md)、[后台命令](HARNESS_BACKGROUND_COMMANDS.md)、[共享工作区](HARNESS_SHARED_WORKSPACE.md)和[状态维护](HARNESS_STATE_AND_ENTRY_GOVERNANCE.md)。
- 工具、记忆和观测见 [MCP](HARNESS_MCP_TOOL_BOUNDARY.md)、[记忆契约](HARNESS_MEMORY.md)、[执行治理](HARNESS_EXECUTION_GOVERNANCE.md)和[服务观测](HARNESS_SERVICE_OBSERVABILITY.md)。
- 数据与算法见[线路数据](DATASET_AND_MODELING.md)、[算法](ALGORITHM_SPEC.md)、[检索](KNOWLEDGE_BASE_AND_HYBRID_RAG.md)、[Portfolio](PORTFOLIO_DESIGN.md)和[指标](METRIC_CONTRACT.md)。

## 历史材料

2026-12-16 整理的历史验收数据库、配套锁文件、临时缓存、工具日志和两级目录的旧任务笔记保存在本机 `railway_dispatch/docs/validation/historical-test-state-202611.zip`。该目录由 Git 忽略，迁移历史证据时请单独复制归档。

复核旧验收时，先将归档解压到独立空目录。包内路径相对于项目根目录，文件大小和 SHA-256 见包内 `SHA256.json`。按原目录成组使用数据库与同名 WAL、SHM 文件。读取历史状态的脚本需要指向解压后的测试目录。不要覆盖当前运行库。

[上游设计参考](HARNESS_DEEPAGENTS_REFERENCE.md)、[早期讨论草案](HARNESS_ARCHITECTURE_WORKING_DRAFT.md)、[任务契约草案](HARNESS_TASK_CONTRACT_DRAFT.md)及[历次验证](VERIFICATION.md)按原时间点阅读。实际验收原始收据位于 validation/。
