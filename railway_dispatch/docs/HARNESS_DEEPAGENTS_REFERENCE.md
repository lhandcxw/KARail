# Deep Agents 架构参考与 KARail 适配边界

日期：2026-11-06。依据 C49：使用现有 `lh`，参考 Deep Agents 的架构组织与实现思路，继续完善 KARail；本阶段不因参考仓库而引入其 SDK、切换 Python 或新建 SDK 环境。

## 参考关系与当前实现

2026-11-07 按可替换组件的分工推进。KARail 的持久任务和业务确认继续由应用层管理，LangGraph 提供原生图检查点和中断，执行定位接口将 Web 的查看入口与领域执行装配分离。这个职责划分适用于 Heavy、滚动和人工核验。见[Deep Agents 的运行时定位](https://github.com/langchain-ai/deepagents#how-is-this-different-from-langgraph-or-langchain)、[KARail 架构与验收](HARNESS_ARCHITECTURE_ACCEPTANCE_20261106.md)。

2026-11-06 后续实现：已将 Heavy／滚动／人工核验的停止、预算、阶段及模型／工具观测装配为共享应用作用域；随后接入 L2 态势工具的有界结构化预览与逐调用完整来源，见 [执行治理记录](HARNESS_EXECUTION_GOVERNANCE.md)。上下文语义压缩、产物外置及存储读取接口建议仍未实现；此前范围纠正记录保留为阶段历史。

Deep Agents 的[上游架构说明](https://github.com/langchain-ai/deepagents/blob/70dfbd597ae3d1ac348f6c46892464868f24b070/libs/ARCHITECTURE.md)将运行时、agent 装配和 harness 中间件分层。其 `graph.py` 组装中间件，`middleware/` 实现具体能力，`backends/` 抽象文件与持久化访问，`profiles/` 调整工具可见性及装配配置。

KARail 当前依赖 LangGraph 与 `langchain-core`，自行实现调度应用服务和领域治理。它不是 Deep Agents SDK 的定制分支。本次引用旨在约束模块职责、复用可适配的实现模式；不是将全部 L1–L4 改写为通用工具循环。

上游源码核对基线为提交 `70dfbd597ae3d1ac348f6c46892464868f24b070`，SDK 元数据版本为 0.7.34；主分支与网页缓存会变化，后续引用应标明核对基线。实际 `lh` 为 Python 3.10.20、LangGraph 1.2.19、`langchain-core` 1.7.4；未安装 Deep Agents 或完整 LangChain。这些版本说明当前环境，不表示 SDK 接入是后续任务。

## 按职责逐项对照

下表“现状”依据当前源码；“适配建议”均为【推测：尚未实施或验收的技术建议】。

| 上游参考职责 | KARail 现状 | 适配建议 |
|---|---|---|
| `graph.py` 集中装配 | [产品工厂](../web/dispatch_service.py)、[领域图](../railway_agent/orchestration/dispatch_graph.py)、[阶段适配](../railway_agent/orchestration/services.py)分别组装服务、控制流和领域调用 | 集中核对配置与依赖注入入口，保持运行机制和领域图分开；不让通用 harness 反向导入 Web 或求解业务 |
| `middleware/` 在模型／工具调用前后治理 | [共享执行作用域](../railway_agent/orchestration/execution_scope.py)装配预算、停止、身份化阶段和观测，连接 Heavy／滚动／人工；[ToolRuntime](../harness/tool_runtime.py)继续执行工具能力与 I/O 校验 | 共同装配已按本轮范围接入；后续按具体调用扩展，不增加竞争性的流程状态或通用插件层 |
| `backends/` 抽象资源访问 | 会话、任务、有效图、提案、经验和服务日志仓储已分工；各有不同事务及归属要求 | 从具体读写用例提取窄接口；不为统一目录而合并不同事实源，不把所有 SQLite 仓储重写为虚拟文件系统 |
| 上下文管理与大结果外置 | [上下文预算](../harness/context_budget.py)采用真实 tokenizer、显式历史边界和当前事实保护；L2 态势工具使用有界结构化预览，成功返回的逐调用完整来源留在原生检查点 | 外置引用与按需读取仍须另行验证 owner、任务／运行／输入／工作区版本及摘要；当前预览不是语义摘要或外置存储 |
| 历史摘要与 memory | [MemoryService](../railway_agent/memory/service.py)连接短期／工作／长期来源，已确认经验复用混合检索 | 历史摘要只作为辅助上下文，原文与证据可追溯；事故事实、硬约束和运行图提交依据继续由程序读取，不被摘要替换 |
| permissions 与人工审批 | 只读工具白名单、候选准入、恢复摘要及人工确认由后端执行 | 区分工具权限、流程继续与运行图提交三个动作；通用工具审批不能替代候选摘要／版本绑定及 PolicyEngine |
| `profiles/` 与 skills | 既有提示模板、工具 Schema、模型路由和阶段服务 | 按层明确配置归属；模型可见工具集合与后端可执行权限分开；不让提示配置授予提交资格 |
| subagents／shell／通用文件工具 | 本阶段不新增多智能体或系统命令权限 | 保留未来接入边界；不为对齐上游功能清单扩大当前调度权限 |

上游参考入口：[SDK 装配](https://github.com/langchain-ai/deepagents/blob/70dfbd597ae3d1ac348f6c46892464868f24b070/libs/deepagents/deepagents/graph.py)、[中间件](https://github.com/langchain-ai/deepagents/tree/70dfbd597ae3d1ac348f6c46892464868f24b070/libs/deepagents/deepagents/middleware)、[后端协议](https://github.com/langchain-ai/deepagents/blob/70dfbd597ae3d1ac348f6c46892464868f24b070/libs/deepagents/deepagents/backends/protocol.py)。

## 后续推进顺序

【推测：技术建议】先处理下面三个明确边界，每项以当前功能和真实测试决定调整范围：

1. **模块与装配边界。** 明确通用运行机制、应用服务、领域阶段、协议适配及展示层的职责，统一读取配置和注入依赖的位置；先核对实际调用，不机械搬目录或新增平行框架。
2. **调用治理边界。** 以现有执行身份、租约和 ToolRuntime 为基础，明确模型／工具调用前后的权限、预算、取消、结果校验与事件责任；保持一个事实源。
3. **上下文与产物边界。** 选择真实超长结果场景评估摘要与完整证据的分离。任何外置接口都先验证归属、摘要、版本、读取权限及重启恢复；尚未实现不写成当前能力。

这些改进继续遵守 [既有决策](HARNESS_DESIGN_DECISIONS.md)：L3 求解失败→L4→L2；所有求解器消费快照；人工确认项目内提交；多会话与单工作区 FIFO；浏览器断线后台继续；服务重启核对后继续；前端只展示后端事实及提交明确命令。

## 本轮范围纠正与核验

此前将“参考上游架构”扩大成了下载参考副本和安装隔离 SDK 环境。用户澄清后，已清理本轮新增的参考副本、隔离环境和项目内下载缓存；新增模型桥及其试验测试已删除，适配器包入口已恢复。未下载 Python 解释器，未改动 `lh` 依赖，也未接入产品 SDK 主循环。

此前验收记录中的 15 项源码指纹逐项核对一致。[清理与环境核验回执](validation/deepagents_reference_cleanup_receipt_20261106.json)记录上述新增目标均已移除、`lh` 包版本不变。撤销试验后仅使用 `lh` 执行核心回归，198 项通过，126.487 秒，见 [该阶段日志](validation/deepagents_reference_cleanup_20261106.log)。随后完成的共享执行作用域及实际验证见[执行治理记录](HARNESS_EXECUTION_GOVERNANCE.md)；上下文语义压缩、产物外置和通用 SDK 中间件仍未引入。
