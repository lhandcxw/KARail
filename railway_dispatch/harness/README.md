# 通用执行与治理模块

`json_preview.py` 提供有界、可核对完整源摘要的结构化 JSON 展示。字符上限不代替宿主 token 预算，完整源保留由调用方负责；不执行领域压缩、存储或权限裁决。

`contracts.TaskConflict` 是存储和命令调用共用的异常类型。持久化记录与工作区摘要使用 `serialization.storage_json`，先按原格式归一化键再排序。预览使用 `serialization.canonical_json`。原 `task_store.TaskConflict`、`task_store._json`、`contracts.portable_copy` 和 `json_preview.canonical_json` 导入路径继续可用。

本目录提供执行和存储机制；KARail 的 L1–L4、快照语义、求解器选择及准入规则由领域和应用模块实现。

通用阶段图允许宿主注入 `stage_scope`；执行身份、预算、停止及模型／工具观测由应用层 [execution_scope.py](../railway_agent/orchestration/execution_scope.py)装配。通用后台命令接受宿主明确识别的 `CommandInterrupted`，仍须人工核对修订号重试。实际范围见 [执行治理](../docs/HARNESS_EXECUTION_GOVERNANCE.md)。

C49 明确本阶段继续使用 `lh`，参考 Deep Agents 的装配／中间件／后端边界；不安装或接入其 SDK。对应关系和后续建议见 [架构参考记录](../docs/HARNESS_DEEPAGENTS_REFERENCE.md)，未实现的模式不列为已完成能力。

| 职责 | 文件 |
|---|---|
| 执行契约与阶段图 | `contracts.py`、`graph.py`、`runtime.py` |
| 任务台账与执行互斥 | `task_store.py`、`ownership.py` |
| 后台人工命令 | `command_store.py`、`command_runtime.py`：幂等回执、容量、OS 票据、显式中断重试；和既有工作线程交接 |
| 有效图版本与人工方案存储 | `workspace_store.py`、`proposal_store.py` |
| 记忆存储与上下文容量 | `memory_store.py`、`context_budget.py` |
| 工具执行与观测汇总 | `tool_runtime.py`、`tool_audit.py`、`model_usage.py` |
| 数据结构与状态维护 | `schema_definitions.py`、`schema.py`、`state_backup.py` |
| 退役调试历史 | `operation_store.py`，只读保留已有记录 |
| 本机服务观测 | `service_observations.py`，MCP 原参数／事件／回执及 OS 票据核对；独立于会话与任务归属 |

KARail 生产阶段由 `railway_agent/orchestration/stage_assembly.py` 装配。`dispatch_service.py` 统一持久任务的登记、领取和命令处理，`dispatch_graph.py`、`rolling_execution.py`、`manual_timetable.py` 分别执行 Heavy、滚动和人工核验。有效图版本和确认提交由 `effective_workspace.py` 管理。HTTP 路由位于 `web/`，任务路由从同一应用服务取得台账和检查点。

`railway_agent/orchestration/task_workbench.py` 从任务台账和命令回执生成操作投影。读取命令回执时沿用孤立命令核对，用户显式继续时仍按实际执行状态核对。聊天与滚动组件读取同一投影。模块验收见[当前能力](../docs/HARNESS_CAPABILITIES.md)。

目录组织参考已核对的 [LangGraph libs](https://github.com/langchain-ai/langgraph/tree/main/libs) 中图、检查点与存储实现的职责分离，以及 [DeepSeek Harness architecture](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/architecture.md) 中服务边界。KARail 继续使用现有 Python 模块和 LangGraph，不迁入 Cordis 或另一套领域框架。

运行数据库、升级前快照与维护备份均为持久资产，不能随入口清理删除。维护命令见 [状态与入口治理](../docs/HARNESS_STATE_AND_ENTRY_GOVERNANCE.md)。
