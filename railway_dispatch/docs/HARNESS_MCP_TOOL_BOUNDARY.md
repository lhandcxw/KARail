# MCP 工具执行边界

2026-11-06 C48 增量：MCP 工具调用现已写入独立服务级日志库 v1，协议返回持久观测 ID，并参与协调备份；未挂靠用户、会话或任务。真实七工具 17 项、SDK 专项 8 项检查通过，见 [服务观测](HARNESS_SERVICE_OBSERVABILITY.md)。下文保留最初执行边界接入阶段的记录；SDK 取消绑定仍未接入。

更新：2026-11-05。本轮处理两个检索工具绕过共享执行边界、非法参数缺少统一审计，以及能力文档与当前实现不一致的问题。

## 当前接线

| 工具 | 协议适配 | 共享执行与校验 |
|---|---|---|
| 五个运行图查询工具 | MCP → 原 `SkillRegistry` → `LangChainReadTools` | `ToolRuntime` 校验能力集合、参数、结果、现有请求预算并记录事件 |
| `retrieve_knowledge`、`retrieve_l1_facts` | MCP → `RetrievalReadTools` | 同一 `ToolRuntime`；MCP 注入实际输出 Schema 校验器，领域检索继续读取原产品知识和 L1 冻结事实 |

检索工具的参数、说明及输出 Schema 从 `mcp_server.py` 拆入 `adapters/retrieval_tools.py`。后者不导入 MCP SDK 或 Web。MCP 层负责协议、序列化、日志和响应元数据；领域检索负责知识路由及事实来源；通用运行时负责调用边界。

七个工具的协议清单 SHA256 在修改前及最终真实协议验证中相同：`ad1fa34a6bbbc45390320559d5f3ef8d9b391c16ef3e348465f84e3093f886ea`。没有通过改变参数或输出结构实现迁移。

## 调用与失败记录

每个已开放工具调用返回 `railway/request_id`、`railway/tool_events` 和 `railway/output_validation`。事件包含原调用标识、独立执行标识、MCP 阶段、调用方类型、只读属性、状态、错误码、耗时和可用结果摘要；验证脚本核对开始／终态配对及返回内容 SHA256。

- 非法参数在共享边界结束为 `invalid_arguments`，不调用实际读取函数。
- 非法返回结束为 `invalid_result`，协议返回格式错误提示，`output_validation=rejected`；参数错误与输出错误分别处理。
- 合法响应即使包含业务失败，仍分别保留工具执行状态及协议结果校验状态。`output_validation=accepted` 表示输出符合协议，不表示检索命中、方案准入或运行图已提交。
- 禁用检索与无匹配继续使用已有 `data.status`，不伪装为已命中知识；未增加自动重试。
- 响应元数据不重复返回原始参数或内部校验异常全文；完整执行事件写入服务 stderr 日志。stdout 继续仅承载 MCP 协议消息。

独立 MCP 进程没有当前网页客户端／任务的归属上下文。元数据明确标注 `observation_scope=mcp_request`、`persisted_in_task_ledger=false`；这些记录没有写入会话或任务数据库。此为最初接入阶段的范围；后续 C48 已实现服务级持久日志，跨协议任务身份绑定仍保留，详见服务观测文档。SDK 取消向领域预算的绑定也不在本轮验收内；当前适配器仅复用调用上下文中已有的协作预算。

## 验证与安装边界

| 检查 | 结果 |
|---|---|
| 修改前核心回归 | 167 项通过，103.829 秒；[日志](validation/mcp_convergence_baseline_20261105.log) |
| 修改前实际 MCP | 七工具、11 项检查通过；[记录](validation/mcp_convergence_baseline_20261105/summary.json) |
| 修改后核心回归 | 167 项通过，104.358 秒；[日志](validation/mcp_convergence_harness_20261105.log) |
| 可选 MCP 适配器测试 | 7 项通过，1.678 秒；包含实际事实读取、禁用／空查询、明确故障注入、预算与协议错误投影；[诊断复验](validation/mcp_retrieval_diagnostic_20261105.log) |
| 最终实际 stdio | 七工具、14 项检查通过；包括实际检索、参数拒绝、禁用检索、资源、协议清单及调用摘要；[记录](validation/mcp_convergence_release_20261105/summary.json) |
| 环境依赖 | 当前 `lh` 和独立 MCP 环境的 `pip check` 均通过；本轮未下载新依赖 |

本轮真实验证未执行 LLM 生成或完整 L1–L4 模型链路；真实 MCP 工具与产品检索没有替换为模拟实现。明确故障注入的单元测试单列统计。

首次六项适配器测试通过。加入 SDK 回调测试后，一轮受限环境测试停在该回调处，未结束，已仅结束核对过命令行的本轮测试进程；同一七项测试在带线程栈诊断的复验中通过，未复现停滞，具体环境原因待确认。原始未完成记录保留，不计入通过结果。最终 stdio 验证在错误分类与元数据精简之后重新完成。

主依赖文件中原有的可选 `mcp` 安装行已移除，SDK 仍在 `requirements-mcp.txt` 单独声明。本机 MCP 环境继承产品 `lh` 依赖；不将 SDK 或 JSON Schema 校验器安装要求扩散到核心 harness 模块。可选测试命令见 [MCP 测试说明](../tests/mcp/README.md)。本轮不改前端、求解器、运行图和实验文件，Portfolio 按 C45 保持未验收。
