# 统一执行作用域与调用治理

日期：2026-11-06。本轮按 C49 在现有 `lh` 中参考 Deep Agents 的装配与调用拦截职责，实施 KARail 自身的共享执行作用域。未下载依赖、安装 SDK 或新建环境。

## 当前实现

[execution_scope.py](../railway_agent/orchestration/execution_scope.py)负责应用层装配：持久停止检查、既有请求预算、模型／工具观测和阶段边界。领域图继续决定 L1–L4、ARDO、候选选择及人工等待。通用 `harness/` 只接受注入的阶段上下文工厂，不反向导入领域模块。

| 职责 | 实现位置 | 边界 |
|---|---|---|
| 停止来源监控 | [execution_control.py](../railway_agent/orchestration/execution_control.py) | 进入时同步读取，运行时轮询，阶段边界再次读取；读取异常传回前台执行栈，不静默丢失监控线程 |
| 执行上下文与装配 | [execution_scope.py](../railway_agent/orchestration/execution_scope.py) | 复用 ExecutionIdentity，绑定 task／run／input／workspace；只作观测关联，不产生新的授权凭据或第二套流程台账 |
| Heavy 执行 | [task_executor.py](../railway_agent/orchestration/task_executor.py)、[dispatch_graph.py](../railway_agent/orchestration/dispatch_graph.py) | 写事件仍核对原任务租约；结构化 L3 失败仍交 L4→L2，不变成基础设施重试 |
| 滚动执行 | [effective_workspace.py](../railway_agent/orchestration/effective_workspace.py) | 使用同一任务作用域，原生阶段增加身份化事件；运行图依据和 FIFO 不变 |
| 人工核验 | [manual_timetable.py](../railway_agent/orchestration/manual_timetable.py)、[proposal_store.py](../harness/proposal_store.py) | 按 owned proposal 写入核验事件；未接纳前不冒充当前任务租约／运行版本；取消后不替换原候选 |
| Light 请求观测 | [request_observations.py](../railway_agent/orchestration/request_observations.py) | 复用模型／工具观测装配，保留会话请求自己的归属与预算，不创建 Heavy 身份 |
| 展示投影 | [model_usage.py](../harness/model_usage.py)、[tool_audit.py](../harness/tool_audit.py)、任务／证据组件 | 保留后端 execution_context；前端展示任务运行或人工方案标签、运行标识及取消／失败信息 |

通用 [阶段图](../harness/graph.py)和[运行时](../harness/runtime.py)增加可选 `stage_scope` 注入点。默认调用保持原接口行为；阶段调用、结果类型检查和可移植数据校验处于注入边界内。回调、监控对象和取消事件不写入图状态。

## 固定治理顺序

1. 应用先完成租约或人工提案归属校验，建立不可变的观测上下文。
2. 同步检查持久停止来源；建立监控，继承父请求的较早截止时间及取消信号。
3. 绑定当前作用域的模型／工具事件接收者。内部任务替换外层请求接收者，退出后恢复，避免重复登记同一次调用。
4. 每个阶段执行前读取停止来源、检查预算、记录开始，并绑定模型／工具阶段名。
5. 执行原领域函数及结果编码／数据检查；返回时再次检查停止来源和预算。
6. 记录阶段结束、取消／超时或失败及实际耗时；异常沿原执行路径传播。退出时恢复上下文并结束监控。
7. 原应用服务分别完成任务等待状态、人工候选接纳或独立确认事务。执行作用域不提交运行图。

`stage.completed` 表示该阶段回调及边界检查返回，不等于候选准入、原生检查点落盘或人工提交完成。恢复位置仍从真实 LangGraph 检查点读取。普通进度订阅可保持既有异常隔离；持久阶段记录直接使用当前作用域的受控写入者，写入失败不能依靠订阅回调吞掉。

## 本轮处理的问题

- **已有停止请求在进入时尚不可见。** 原监控首先等待轮询间隔；现在先同步读取，阶段前后也同步检查。
- **监控读取异常只终止线程。** 原路径可能留下未置位的取消信号；现在设置协作停止并以 `ExecutionControlError` 传回执行栈，保留读取异常原因。
- **人工核验停止后仍进入后续阶段。** 现由原任务状态、修订号、原运行及工作区版本共同检查核验是否仍有效。实际 L3 返回后若已登记停止，不执行 L4，也不接纳人工候选。
- **滚动／人工阶段缺少同等观测。** 现有 `karail_execution_context_v1` 区分 `task_run` 与 `manual_proposal`；人工事件使用提案运行标识。模型与工具汇总保留该关联字段，旧事件无字段时不补造上下文。

人工核验的停止／预算到期将提案记为 canceled，原任务候选保持原有版本；显式任务终止仍使任务进入 terminated。基础设施异常保留 validating 提案及原生检查点，沿既有明确命令续接路径处理，不自动重复核验。人工候选接纳及最终确认仍单独核对状态与版本，未由作用域检查替代。

对可明确识别的停止控制读取异常，应用将 `ExecutionControlError` 映射为通用后台命令的 `CommandInterrupted`，回执进入 interrupted，并保留原提案。原有 `/commands/{id}/retry` 在核对命令与任务修订号后显式续接；原始输入和提案标识不变，已存快照不重做。其他命令异常仍按原失败分类处理，不扩大所有失败的重试资格。

## 验证记录

本轮[验收汇总](validation/governance_acceptance_summary_20261106.json)关联实际报告、运行环境和 20 个源码／测试文件的 SHA-256。各类检查分别计数，不合并为独立测试总数。

| 检查 | 本轮结果 |
|---|---|
| 修改前基线 | 198 项通过，125.066 秒：[日志](validation/governance_baseline_20261106.log) |
| 原问题复现 | 4 项均失败，包含实际人工验证后登记停止及真实滚动缺少阶段记录：[原日志](validation/governance_defects_before_20261106.log) |
| 定向回归 | 43 项通过，75.733 秒：[日志](validation/governance_targeted_20261106.log)；嵌套原生查询工具、接收者隔离及预算恢复等另有 [8 项检查](validation/governance_scope_20261106.log) |
| 最终核心 | 205 项通过，154.204 秒：[最终日志](validation/governance_core_final_20261106.log)；前轮 204 项通过记录保留 |
| 实际检查点续接 | 13 项通过，70.680 秒；复用真实上游 L1／快照／L2，实际 L3／L4 和 1 次新生成：[记录](validation/governance_resume_live_20261106/summary.json) |
| 实际滚动 HTTP／新进程 | 35 项通过，30.602 秒；实际 FCFS、连续扰动、确认、FIFO、冷队列与停止：[记录](validation/governance_rolling_live_20261106/summary.json) |
| 实际人工 HTTP | 最终 40 项通过，0 次生成；监控读取异常成为可核对中断，HTTP 显式重试复用同一提案及快照；再在实际 L3 后登记终止，L4 未调用，提案取消，工作区不变：[记录](validation/governance_manual_retry_http_20261106/summary.json)与[原事件](validation/governance_manual_retry_http_20261106/governance_events.json)。前轮 34 项另行保留 |
| 原始事件回读 | 7 项通过；核对模型调用起止配对、真实阶段、身份、人工取消及耗时：[记录](validation/governance_event_readback_20261106.json) |
| 实际 Light SSE | 6 项通过，2 次实际生成及原生只读工具调用；原历史输入不变、真实 token 预算及请求观测通过：[记录](validation/governance_light_sse_20261106/summary.json) |
| 求解器与前端 | 16 项求解检查通过，8.833 秒：[日志](validation/governance_solvers_20261106.log)；五个 JS 组件通过，新增人工来源与取消／超时的纯文本呈现检查 |
| 状态维护 | 实际任务、提案处置和上下文事件备份／新目录恢复 4 项通过：[记录](validation/governance_state_maintenance_20261106.json) |

最终人工回读按提案标识区分先前已接纳方案与后续取消方案，5 项通过，见 [记录](validation/governance_manual_final_readback_20261106.json)。不能将同一任务历史中已有的 L4 记录误认作取消后仍运行 L4。

人工 HTTP 的等待及监控读取异常均为明确的受控故障条件；领域验证、FCFS、约束检查和生成结果未伪造。全部运行图确认、停止和恢复发生在验证目录。未改动用户有效运行图、会话、实验原文件或依赖版本。

## 当前边界

协作式停止仍不能强制打断任意 GPU forward 或未检查预算的同步函数；本轮补齐进入和返回边界，以及监控异常传播，不承诺立即结束底层计算。人工提案监控与任务租约监控使用不同校验源；模型可见工具、程序执行权限、人工继续与最终提交仍分别治理。

共享作用域覆盖已领取任务与人工核验；权重预加载、外部服务初始化和 MCP SDK 的取消映射不因此获得同等控制。后三者继续按原有宿主实现与已有边界管理。

本轮是 C49“调用治理边界”的实际增量，不表示上下文语义压缩、大结果外置、通用 SDK 中间件或 MCP 取消映射已经实现。后续产物外置仍先选真实超长场景，另验归属、摘要、版本和读取接口。

## 结构化工具观测增量（2026-11-06）

L2 原先对态势工具数据直接取序列化文本前 1500 字符。实际 XSD 车站查询的数据部分按旧格式序列化为 2037 字符，旧路径在字符 1494 处产生未结束字符串；同名工具的多次返回还会覆盖 `awareness_data` 中的前一次结果。复现见[车站查询原日志](validation/observation_defects_before_station_20261106.log)。

[json_preview.py](../harness/json_preview.py)现生成 `karail_json_preview_v1`：保留完整源对象的规范 JSON SHA-256、原字符数及 `truncated`。完整对象容纳不下时，使用 `preview_type=path_samples`，给出样本的原始键／索引路径和精确值、容器原数量；长字符串使用明确的 prefix，不能当作全文。预览自身的规范 JSON 不超过 1500 个 Unicode 字符，外层调用标识／状态／运行图来源和模板文字另外计算；总输入仍由原实际 tokenizer 预算检查。它不是 1500 token 的承诺，也不是语义摘要。

[L2](../railway_agent/workflow/layer2_planner.py)仅在态势工具消息处使用上述预览；按 C50 退役 Oracle 后，必需预查询仅保留 Portfolio。求解器适用规则和 L3→L4→L2 不变。新增 `tool_evidence.observations` 按调用保留原参数、适配器完整返回、实际送入后续规划的结构化视图及展示标签；调用主体和 execution ID 来自真实 ToolRuntime 事件。原 `planner_decision.awareness_data` 继续保留每工具最新值。有效工具返回的源摘要可与审计 `result_sha256` 核对；参数拒绝等适配器失败诊断仍须结合对应失败事件读取，不能据预览推断工具已执行。

前端候选面板提供“查看本轮工具预览与完整返回”；证据组件将后端预览与完整返回分别折叠，均通过 `textContent` 展示。历史候选缺少新字段时继续使用原展示。前端不生成摘要、推断结果完整性或授予准入资格。

该增量复用原生 L2 输出及检查点，不新增数据库、迁移、文件存储或读取权限。成功返回的 L2 产物保存逐调用结果；L2 返回前的进程故障不因此获得完整结果持久化。完整返回与兼容字段仍有重复，不宣称已实现去重、大结果外置或按需取回。预览可能省略规划所需事实，仍需通过较小范围查询或后续独立产物读取契约处理；本轮不验证所有场景的策略质量。

修改前基线 205 项通过（151.182 秒）；Oracle 退役前核心 211 项通过（155.677 秒），保留为阶段记录。退役后最终核心 211 项通过（154.767 秒），预览 6 项、工具治理 5 项及五个前端组件通过，详见[最终验收汇总](validation/oracle_observation_acceptance_20261106.json)。

最终[真实验收](validation/oracle_removed_observation_live_20261106/summary.json)通过 20 项：启用真实检索，取得 3 个来源；两次初始查询由验收程序实际发起，并明确记录主体；随后完成 1 次实际 L2 生成、新进程只读回查原生检查点。输入 4102 token，输出上限仍为 512，整个验收 291.772 秒。预览分别为 1390／1383 字符，保留首行实际时刻表；[原始视图、领域编码及说明投影回读](validation/oracle_removed_observation_live_20261106/projection_readback.json)另有 4 项通过。此项验证检索／工具／L2／检查点，不表述为重新执行完整 L1–L4 调度或求解器矩阵。

首版有界预览虽然通过格式、摘要和长度检查，但真实回读发现没有保留任何时刻表样本行，见[未通过的有用性核对](validation/observation_usefulness_before_20261106.json)。因此替换为带路径的完整样本，并补充“首行实际时刻表仍可见”的断言。此前真实推理记录保留为阶段证据，不代替改动后的验收。

## C50：Oracle 产品工具退役

用户已明确删除该工具，取代 C44 的未核验启发参考保留方向。现移除 `query_oracle_stats` 的 L2 Schema、分派、预查询、结果校验和执行方法，删除产品 `oracle_rule_engine.py` 及其包导出、专用 `oracle_buckets` 配置和相关提示指令。当前 L2 为七工具；Light 五工具和 MCP 七工具的既有协议不变。删除前文件摘要见[范围记录](validation/oracle_retirement_scope_20261106.json)。

Portfolio 按 C45 保持未验收资格，不因 Oracle 移除而自动取得推荐资格；其不可用时仍按当前快照、约束和求解器适用条件规划，实际求解和 PolicyEngine 准入分开。保留旧统计章节的检索降权、历史事件读取和说明治理测试，不再将这些兼容处理称为 Oracle 工具。

历史检查点、候选和实验材料不重写；旧 L2 结果被合法复用时仍保留当时来源，重新规划才使用新工具集。已经运行的后端须重新加载进程以采用新注册表和提示词。不以删除工具推断生成文本绝不会出现相关字样。

验证程序首轮误写站名、随后重复启动两个验收进程；已核对本轮脚本及解释器后停止这两个进程，保留[错误输入回执](validation/tool_observation_live_20261106/runner_abort_receipt.json)和[重叠启动回执](validation/tool_observation_live_20261106_final/runner_abort_receipt.json)，分别记录开始 1／0 次生成，均未完成。改为从运营数据读取徐水东／XSD 后串行验收。本增量共完成 2 次生成：Oracle 移除前一次、移除后最终一次；另一次被中止的生成未计为完成。本轮无依赖、环境、数据库 schema 或用户有效图变更，静态边界检查为 254 模块／1012 条本地导入边，无反向依赖和重复非空源码／全局 JS 函数。
