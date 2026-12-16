# KARail harness 主线复核

日期：2026-11-05。范围：本机产品任务主链路、工具治理、恢复一致性与证据展示；不修改实验、权重和产品运行数据。

本文件对应工具／恢复阶段的复核。随后已完成状态升级、协调备份、新目录恢复、会话／独立调试观测及显式 token 历史边界，最新状态以 [状态维护与入口治理](HARNESS_STATE_AND_ENTRY_GOVERNANCE.md) 为准；以下“尚未覆盖”保留其阶段含义。

## 当前架构的实际状态

当前产品 Heavy 入口已使用 LangGraph 的 L1／快照／L2／L3／L4 图与 SQLite 检查点，应用运行时管理任务归属、队列和生命周期；人工确认事务更新有效运行图并归档经验。该结论有源码与真实主路由收据支持，不以五类目录或依赖安装数量作为依据。

| 职责 | 已核对的接线 | 尚未覆盖的范围 |
|---|---|---|
| 运行时 | 后台任务、工作区串行、租约、停止、恢复摘要、修订号与事务绑定 | 企业岗位；独立调试入口的完整任务化迁移 |
| 编排 | LangGraph 阶段持久化与人工等待；结构化求解失败仍按 L3→L4→L2 流转 | 其他旧入口仍需分别验收；同步底层计算采用协作停止 |
| 工具 | 五个 LangChain 只读工具与八个 L2 引用工具接共享 ToolRuntime；保留 MCP 协议适配 | L3 求解与其他旧技能仍通过显式领域服务／注册表，不宣称所有技能已统一；两个 MCP 检索工具保留原适配 |
| 记忆 | 同会话历史、当前输入版本／检查点引用、已确认经验及既有混合检索 | 动态上下文压缩；旧 CaseRetriever 与新经验库的进一步归并 |
| 模型与输出 | 实际任务生成记录、程序规划摘要、候选约束／PolicyEngine 准入、Oracle 资格标签 | 入口分类、独立 Light、嵌入和预热尚未纳入同一持久调用总账 |

数据库之间的协调备份／版本化迁移工具尚未提供；现有流程契约不匹配会拒绝继续，不等于已具备自动迁移。前端只查询与展示后端结果，提交用户操作。

## 本轮复现和处理的问题

| 问题 | 核验依据 | 当前处理 |
|---|---|---|
| L2 工具调用不进入统一事件；模型调用 ID 丢失 | `Layer2Planner._execute_tool()` 独立分派，态势调用携带 accident_card 时绕过 LangChain 桥接；真实 Oracle 查询的事件列表为空 | 共享 ToolRuntime；保留原调用 ID，每次调用另有 execution_id；程序预查询、模型工具请求、缓存命中及原调用来源分别记录 |
| 取消被转换为普通工具失败 | 给实际态势注册表注入 TimeoutError，原调用未抛出取消 | L2 辅助方法传播 TimeoutError，统一边界在工具前后检查原 RequestBudget；不增加自动重试 |
| 恢复批准与实际领取之间缺少修订号绑定 | 在服务等待执行位置期间进行一次真实 SQLite 继续／失败周期，旧批准仍到达初始化 | 等待执行位置后重检；Heavy、滚动及纠正恢复将 expected_revision 带入实际事务；恢复事件保存 reviewed_revision |
| 结果类型校验与成功判断不一致 | 明确的非法结果夹具将 success 设为文本 `"false"`；类型转换校验不能替代对原结果的判断 | 要求布尔成功标记与实际结果字段类型；非法结果以 invalid_result 结束，不作为成功 ToolMessage |
| Oracle 统计资格没有随结果传递 | 源码说明百分比来源未核验，实际工具 source=oracle_rules | 用户确认 C44；保留规则与排名，返回 reference_qualification，明确为未核验启发参考及非校准概率，进入 L2 实际上下文和工具审计 |

前三项的原始复现见 [失败记录](validation/tool_recovery_reproduction_20261105.log)。受控取消、非法结果和竞争调度属于明确的故障注入／契约测试，不计为真实模型生成。

共享边界不导入 Web 或领域裁决；参数校验与结果校验由适配器显式传入，LangChain core 仍处理 StructuredTool／ToolMessage。Graph 与 ToolRuntime 没有增加另一套 Agent 主循环。

## 工具事件与查询契约

- `karail_tool_event_v2`：保留原工具 contract_version，增加 execution_id、stage、actor、access、result_contract、cache_hit、source_call_id；成功或失败有终态及耗时，合法结果保存 SHA256。
- call_id 在原始模型调用存在时保留原值；execution_id 对每次调用生成，缓存命中也有独立记录。统计的 recorded_calls 是记录到的逻辑调用数，不等同于物理后端计算次数。
- 拒绝、参数错误、执行异常、非法结果、领域失败、取消／超时分别记录；未命中是有原因的查询结果，不伪装为成功匹配。
- `GET /api/dispatch/tasks/{id}/tools` 先核对 owner，后端按 execution_id 聚合当前及历史运行事件，显示缓存、错误、来源资格和缺少终态的记录。原事件保留于 task_events，无新增数据库。
- 前端“查看工具执行与失败记录”只展示此查询结果。未增加前端规划、准入或恢复节点推断。

现有参数校验器覆盖项目已使用的 JSON Schema 子集；工具运行时沿用请求预算，不提供强制终止任意同步函数的能力。新工具仍需声明可调用集合、参数、返回契约与实际验证，不能仅增加一个名称。

## 实际测试发现的数据资格问题

本轮实际 Portfolio 返回 `matched=false / solver_contract_requalification_required`：冻结发布记录未声明当前求解约束契约，当前链路没有把其历史排名作为已验证的当前排名。恢复其匹配资格需要按当前约束重新验收，不在本轮通过修改标记实现，也不修改冻结实验数据。

Oracle 现按 C44 保留为启发参考，confidence 是规则表标签计算出的启发式分值；来源统计和当前求解契约资格未核验。生成说明仍单列为未准入原文，实际候选仍通过程序验证与 PolicyEngine。基准模型差异继续单列，历史案例的总延误不等同于本次扰动的因果影响。

L4 的 `avg_delay_minutes` 仍沿用 L3 上游平均口径，`check_metrics()` 不将其静默转换成另一种定义；固定列车集合的平均最大出发延误有独立字段。平均指标不能未经口径对齐直接跨求解器比较。本轮没有改动该研究统计定义，后续需连同展示标签与对比入口专项验收。当前解释检查覆盖字段、时刻、数值、引用和准入结论，结果中也明确注明“非全部语义证明”。

## 验收记录

- 修改前：137 项 harness 检查通过，见 [基线](validation/harness_audit_baseline_20261105.log)。
- 初次真实工具主线：[24 项检查／4 次实际生成／328.412 秒](validation/tool_mainline_20261105_run1/summary.json)通过，含真实模型、BGE-M3、实际求解、候选／工具 HTTP 和人工确认。
- 用户确认 Oracle 标签后的[最终主线](validation/tool_mainline_20261105_final/summary.json)：26 项检查全部通过，4 次实际生成，402.385 秒；Oracle 标签、工具审计与 L2 证据一致性通过。[实际审计返回](validation/tool_mainline_20261105_final/tool_audit.json)保留。
- [最终 149 项 harness 回归](validation/tool_qualified_harness_final_20261105.log)通过；包括真实 SQLite／OS 锁、实际只读工具及明确标注的阶段／生成／非法结果夹具。[提示接线检查](validation/oracle_prompt_qualification_20261105_final.log)单独替换生成接口，工具查询与提示构建为实际实现；不将该检查计为真实生成次数。
- MCP：[现有独立环境的七工具、11 项检查](validation/tool_mcp_20261105_run2/summary.json)通过。首次误用 lh，因该环境未安装可选 MCP SDK 而未启动，原日志保留；未新增依赖。
- [16 项求解器检查](validation/tool_solver_release_20261105.log)、[四个前端组件及语法检查](validation/tool_frontend_release_20261105.log)、[六个真实 HTTP 路径](validation/tool_web_http_20261105.json)通过；未执行浏览器视觉验收。
- 一个恢复测试夹具错误读取公开接口隐藏的 lease_token，现通过测试内 SQLite 读取核对；一个提示接线夹具遗漏解析阶段提供的 tier，现使用原解析器。未为通过测试而增加生产字段或放宽检查。原始失败日志保留。

测试状态、候选和确认版本均位于隔离目录；没有提交产品有效运行图，也没有修改实验材料。依赖检查与运行资产盘点通过；源文件盘点无完全相同的非空 Python 文件或重复全局 JS 函数，该静态结果不授权删除。

## 后续主线次序

【推测：工程建议】下一阶段优先收敛全部产品入口的任务／事件归属、运行状态的协调备份与升级、真实多扰动连续运行验收，再处理上下文 token 预算与记忆治理。企业角色、预测工具和多智能体仍按已确认阶段边界推进。以上是后续建议，不是本轮已实现能力。
