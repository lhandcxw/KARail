# KARail harness 架构复核与阶段验收

2026-11-08 大型阶段结果引用原型。以同一 SQLite 文件保存阶段内容和 SHA-256 引用，验证范围限定为独立运行副本。经同样的 SQLite 压实后，6 项滚动样本由 57.79 MiB 降至 11.61 MiB，真实 Heavy 样本由 38.84 MiB 降至 4.63 MiB。滚动和 Heavy 的候选、原生状态及协调恢复回读一致，Heavy 的完整历史诊断一致。另一个真实人工核验档案通过候选和原生回执回读。从已保存快照实际续接 L3 后，两种格式的候选摘要与提交图一致。两类受控 SQLite 写失败均回滚新增引用内容，损坏引用在读取时被拒绝。复验默认清理工作副本。见[原型验收](validation/checkpoint_references_20261108/summary.json)。

【技术建议】试点接入优先选滚动新增任务。先将引用完整性纳入备份检查，并在新旧格式并存的状态上复验进程退出、恢复和回退。现有容量结果来自本机有限样本，内存占用与长期磁盘增长待测。

2026-11-08 检查点容量实测。使用实际运营数据和 FCFS 连续确认 6 项滚动任务，每项绑定前一版确认图。1、3、6 项后的备份均在新目录恢复并核对候选摘要。候选读取时间为每个样本 7 次服务调用的中位数，备份和恢复时间为对应样本的单次本机测量。见[容量与读取结果](validation/crash_and_storage_20261108/storage/summary.json)和[写入体积分布](validation/crash_and_storage_20261108/storage_channel_profile.json)。

| 隔离样本 | 检查点库 MiB | 候选读取中位秒 | 备份秒 | 恢复秒 |
|---|---:|---:|---:|---:|
| 滚动 1 项 | 8.36 | 0.252 | 0.217 | 0.071 |
| 滚动 3 项 | 28.14 | 0.227 | 0.366 | 0.132 |
| 滚动 6 项 | 57.79 | 0.277 | 1.164 | 0.313 |
| 已存真实 Heavy | 38.84 | 0.666 | 0.620 | 0.204 |

【技术建议】先对 `outputs` 及 Heavy 的 `dispatch` 历史做引用式存储原型。滚动样本的 `writes` 表中，`outputs` 占 24,563,138 / 24,570,318 字节。待核对跨版本的候选摘要、历史诊断和恢复后，再决定是否改动产品检查点。本轮规模只覆盖 6 项连续滚动和一份已存 Heavy，长期增长曲线待实测。

2026-11-08 恢复与提交复核。KARail 以任务台账和工作区事务记录终止及发布事实，用 LangGraph 检查点定位可继续的节点。检查点已经停在人工等待时，显式恢复只补齐任务状态。已提交的回执可按原版本和候选摘要补记，网页使用原确认接口并提交当前任务修订号。结构化求解失败仍走 L4→L2。参见[本轮验收](validation/recovery_boundary_20261108/summary.json)和 [LangGraph 中断文档](https://docs.langchain.com/oss/python/langgraph/interrupts)。

待评估的是长期保留与大型阶段结果的存放方式。上一轮真实运行备份的 Heavy 检查点库为 38.84 MiB。当前候选、跨轮次诊断及恢复依赖已有结果。变更前需先明确留存要求，验证结果引用、历史读取和备份恢复的一致性。见[原始验收](validation/framework_cleanup_20261108/summary.json)和 [LangGraph 持久化文档](https://docs.langchain.com/oss/python/langgraph/persistence)。

2026-11-08 滚动执行边界。网页表单由 `DispatchService` 登记并返回 202，候选读取、确认和终止复用同一服务。`RollingExecution` 接收后台租约，执行滚动领域图。`EffectiveWorkspace` 提供按版本读取、快照绑定、确认和基准恢复。共享服务对当日工作区统一使用配置基准，对历史工作区使用该日持久基准。见[工作区职责](HARNESS_SHARED_WORKSPACE.md)和[本轮验收](validation/rolling_execution_boundary_20261108/summary.json)。

2026-11-07 Heavy 阶段装配增量。产品工厂直接创建 `DispatchStages`，后台领取后按租约中的工作区版本绑定阶段。L1 通过阶段接口取得独立知识视图，L2 按有效图和对应工具注册表构造，L3 继续使用原生快照，L4 继续负责程序验证与评价。`EffectiveWorkspace` 的同步绑定接口转为显式适配入口。

事故卡到快照请求的转换、失败反馈、策略判定、轮次可行性和候选排序归入共享领域规则，原生图与同步入口调用同一实现。见[阶段装配](../railway_agent/orchestration/stage_assembly.py)和[本轮验收](validation/native_stage_assembly_20261107/summary.json)。

2026-11-07 执行检查点治理。`TaskStore` 保存任务的归属、输入版本、运行标识及工作区版本。应用层的 `execution_checkpoints.py` 据此定位 Heavy、滚动或人工核验图，执行详情、恢复核对、候选读取与确认回执共享定位规则。滚动异常未写全图版本时，仍按持久任务类型选原滚动图。任务类型与已登记的检查点文件或图版本冲突时拒绝读取。

LangGraph 的检查点按线程保存状态，恢复时使用同一线程，中断节点可能从头运行。KARail 将恢复准入交给应用服务，将有效图写入交给人工确认事务，事务完成后由图记录回执。只读查看以原图拓扑读取阶段状态，滚动和人工的回执装配只提供等待节点所需的能力。v4 自动图可以查阅已保存的状态，产品恢复继续使用当前 v5 契约。见[持久化](https://docs.langchain.com/oss/python/langgraph/persistence)、[中断](https://docs.langchain.com/oss/python/langgraph/interrupts)及[本轮验收](validation/execution_checkpoint_routing_20261107/summary.json)。

2026-11-07 运行时增量。产品后台的 Heavy 和滚动任务统一由 `DispatchService` 领取。`TaskStore` 提供各空闲工作区的 FIFO 队首，领取事务核对工作区、任务和修订号，并绑定当时的有效运行图。应用服务凭冷启动核对状态放行队首，再将租约交给对应领域图。每次后台循环只交接一份新租约。

Heavy 初始化纳入已领取运行，初始化失败和期间的停止都关联同一任务。恢复中的人工纠正也凭已核对任务的队首标识重新领取。显式同步库入口保留独立调用方式。证据见[队列准入验收](validation/queue_admission_20261107/summary.json)。

日期：2026-11-06。范围：当前本机浏览器产品入口、KARail 领域层、harness 运行设施、MCP 只读接口及隔离测试。实验、权重、原始资料和用户运行库未改动。

后续工作台统一已按既定优先级接入：滚动／聊天使用共享任务组件的独立实例，恢复、证据、人工入口和历史图表归于同一展示实现，原生后端规则保持不变。实际浏览器受控故障恢复、确认及刷新后查看通过，核心223等证据见[共享工作台汇总](validation/shared_workbench_20261106/summary.json)。文末“先统一任务页与滚动页”的建议已在该范围内落实；后续按原顺序打磨摘要输出与故障覆盖。

## 架构结论与开源组件定位

源码与实测显示：LangGraph 已进入产品执行路径，承担 Heavy 的 L1／快照／L2／L3／L4、ARDO 回流、候选选择和人工等待；滚动与人工核验也使用原生图和 SQLite 检查点。聊天、滚动提交和后续队列现在通过同一后台应用服务交接。前端负责展示依据和提交明确命令，未承担求解、恢复节点选择或方案准入。

【推测：架构评审判断】在已确认的“本机、单工作区串行 Heavy、项目内人工确认”范围内，当前主架构具备转入细节打磨的基础；继续工作可优先围绕交互、输出质量、场景覆盖和运维完善。此判断不表示全部代码均已安全审阅，也不表示基准运行图准入、服务器部署或现场调度资格已完成。

2026-11-06 实装版本核对：`langgraph 1.2.19`、`langgraph-checkpoint 4.3.1`、`langgraph-checkpoint-sqlite 3.1.3`、`langchain-core 1.7.4`；本轮未升级依赖。[官方概述](https://docs.langchain.com/oss/python/langgraph/overview)将 LangGraph 定位为运行时与低层编排框架，不规定提示词或 agent 架构，也不要求引入 LangChain 主循环。KARail 的任务归属、工作区版本、工具权限和 PolicyEngine 仍由产品实现。

[官方持久化说明](https://docs.langchain.com/oss/python/langgraph/persistence)区分检查点和跨线程存储；本项目的检查点、会话库、任务台账、经验与服务日志具有不同职责，不要求迁入同一个 LangGraph state。自建仓储与开源编排原语在当前代码中分别承担这些职责。

## 五类模块实际接线

| 模块 | 当前职责与实现依据 | 当前边界 |
|---|---|---|
| 运行时引擎 | [DispatchService](../railway_agent/orchestration/dispatch_service.py)、[TaskExecutor](../railway_agent/orchestration/task_executor.py)、任务／命令台账、OS 锁和协作停止；HTTP 断开不取消任务 | 本机运行；不是分布式工作池，原生计算不承诺立即停止 |
| 编排引擎 | [领域图](../railway_agent/orchestration/dispatch_graph.py)、[通用运行时](../harness/runtime.py)、滚动／人工原生图、身份和流程契约检查 | 结构化 L3 求解失败经 L4→L2；基础设施异常才按实际未完成节点显式续接 |
| 工具层 | [ToolRuntime](../harness/tool_runtime.py)、LangChain core 桥接、L2 引用工具和 MCP 检索适配；能力集合、参数／输出校验及调用审计 | 不把全部旧技能称为已迁入共享执行器；求解器仍是受领域图及快照契约控制的业务服务 |
| 记忆子系统 | [MemoryService](../railway_agent/memory/service.py)、会话、工作产物、已确认经验自动归档及既有混合检索；实际使用来源与检索预览分开 | 经验不替代当前事实和验证；自动语义压缩／遗忘、跨 owner 共享未接入 |
| 模型集成与输出治理 | [本地适配器](../railway_agent/adapters/local_llm.py)、token／调用记录、上下文预算、L1 复核、L2 规划契约、L4 说明检查与程序事实回退 | 解释质量与领域方案准入分别记录；不能将程序回退算作原始草稿通过 |

通用 `harness/` 不导入产品领域或 Web，领域模块不反向导入 HTTP 层。[静态架构审计](../scripts/audit_architecture.py)新增 `--strict`，对这两类反向依赖报错。该检查针对可解析的本地导入，不覆盖任意动态加载或证明所有模块设计均已最优。

## 本轮发现与处理

1. **滚动产品入口仍在 HTTP 中求解。** 首次提交及确认后下一项执行原先同步调用 `run_queued_rolling()`。现将纯登记提取为 `enqueue_rolling()`，产品 HTTP 由 DispatchService 接收并返回 202；队列、模型和求解不在请求生命周期内执行。原同步 `submit_rolling()` 保留为明确的库接口。
2. **操作已登记却因后续线程启动失败返回 500。** 实际复现终止已生效而 HTTP 失败。现保留终止／确认的真实回执；新任务启动失败仍返回已保存的 queued 任务，记录 `worker_start_failed` 与显式启动提示。确认后的下一项执行由后台唤醒，启动失败不改写已提交事实。
3. **HTTP 回退缺少独立 Host 约束。** 来源检查原先只比较 Origin 与请求 Host。当前在生成 owner 之前限制 `localhost`、`127.0.0.1`、`::1`，拒绝主机名后缀伪装、userinfo、路径及非法端口，并保留跨来源校验。动态端口可用；本轮未开放内网主机名或通配允许集合。真实浏览器 DNS 重绑定未测试；当前证书存在，不能将条件风险表述为当前 HTTPS 可利用。
4. **冷启动前从未领取的 queued 任务可能自动执行。** 新请求原先会唤醒并直接执行旧队首。本轮按 C26 为每个冷服务实例保守登记已有队列：旧队首先展示原输入、修订号、工作区和领取依据；继续须提交当前服务签发的摘要令牌及匹配修订号。仅携带重启前修订号不能代替新摘要。未核对的队首不被跳过。当前服务中刚登记的任务不增加该关卡，浏览器断线不构成服务冷启动。

冷队列关卡在新服务实例构造时重建，批准事件进入现有任务库；无新 schema。另一实例的批准不会自动授予本实例执行资格。它是首版本机后台的保守策略，不是多服务器队列协调协议。低层库调用和专门注入的同步工作区适配器不属于网页后台路径。

恢复采用原生图检查点，但不是任意指令位置继续。[官方中断文档](https://docs.langchain.com/oss/python/langgraph/interrupts)指出恢复会重新进入中断所在节点，节点副作用须幂等或独立处理。KARail 的运行图提交以数据库事务和回执去重；上游已有产物能否复用，以对应运行身份、流程契约和实际检查点为准。

## 本轮验证

[汇总记录与 15 项源码指纹](validation/architecture_acceptance_summary_20261106.json)聚合实际报告；每项原始结果仍独立保留，未把不同阶段的检查相加成新的独立用例数。

| 检查 | 结果与原始记录 |
|---|---|
| 修改前核心基线 | 190 项通过，111.778 秒：[日志](validation/architecture_core_baseline_20261106.log) |
| 原缺陷复现 | Host／HTTP 阻塞／已终止却返回 500：[原日志](validation/architecture_defects_before_20261106.log)；冷队列未经核对实际运行：[原日志](validation/architecture_cold_queue_before_20261106.log) |
| 当前核心回归 | 198 项通过，121.929 秒：[最终日志](validation/architecture_core_release_final_20261106.log)；含 Host／回执／冷队列令牌与现有恢复、备份、记忆、工具检查 |
| 可选 MCP SDK | 8 项通过，1.310 秒：[日志](validation/architecture_sdk_20261106.log) |
| 实际产品聊天主线 | 13 项通过；4 次实际生成，435.672 秒；旧总循环调用 0：[记录](validation/architecture_product_live_20261106/summary.json)。该次在本轮入口调整前运行；变更后另做以下恢复／滚动／人工测试 |
| 实际图续接 | 13 项通过；复用真实 L1／快照／L2，实际执行 L3／L4，新生成 1 次，63.497 秒：[记录](validation/architecture_resume_live_20261106/summary.json) |
| 实际滚动／冷启动 | 最终 35 项通过，28.410 秒，异常字段为空：[记录](validation/architecture_rolling_acceptance_20261106/summary.json)；含实际新进程、不跳过旧队首、当前服务摘要令牌、错误 Host 及两次实际滚动求解／确认。前次 23 项不含完整冷队列检查 |
| 实际人工接管 | 26 项通过；完整人工表拒绝／接纳、独立确认与滚动停止；0 次生成：[记录](validation/architecture_manual_live_20261106/summary.json) |
| 实际 MCP | 7 工具、17 项检查通过，实际检索和独立服务日志：[记录](validation/architecture_mcp_live_20261106/summary.json) |
| 求解／领域约束 | 16 项通过，8.708 秒：[日志](validation/architecture_solvers_20261106.log)；不是以伪造求解输出测试 |
| 状态维护 | 实际滚动状态备份／新目录恢复 4 项通过，包含启动失败事件、任务、工作区与不自动继续：[记录](validation/architecture_maintenance_20261106.json) |
| 前端与资产 | 五个 JS 组件通过；主机边界、静态依赖边界及运行资产根另有定向检查；无运行必需根缺失，未恢复对历史目录的隐式依赖 |

首轮新增确认测试全局注入 `Thread.start` 失败，连 LangGraph 自身的回执线程也被阻断，导致 196 项中 1 项失败；随后将故障限定为应用后台启动，196 项复验通过。非法端口测试也曾在测试客户端 URL 解析阶段报错，改为直接运行真实 WSGI 链验证服务端行为。失败日志保留，不修改产品约束迎合测试。

本轮真实 L4 原始记录有一份 JSON 未闭合，检查结果为 `explanation_validation.passed=false`、说明来源为 `grounded_fallback`。程序事实说明继续呈现已验证方案，未接纳该草稿。这是输出治理实际生效的证据，摘要格式稳定性仍属于后续打磨范围；不能据此认定原始生成格式已稳定。

所有调度确认和基准恢复均发生于验证目录，未提交用户有效运行图。滚动测试的两处求解前等待与一次工作线程启动异常为明确的故障注入，随后调用原求解器，不伪造模型或求解结果。

## 安全审查范围与后续工作

本轮 Codex Security Standard 审查包含独立基线、架构映射及状态／工具边界复核；47 个去重文件完成全文审阅，大型前端与其余领域／检索代码仍有未逐行覆盖部分。报告保存的是处理前快照，记录 1 项具有部署条件的中等风险；上述 Host 处理及后续回归记录另外保留。扫描工具还报告“扫描期间目标不可用、按原快照保存”的警告；实际项目文件与后续测试可访问，不将该报告当作当前工作树的完整安全认证。

- [生成的安全报告](C:/Users/luhang/.codex/state/plugins/codex-security/scans/my-project/9301b066d1c257e6fd71424c78d31cd9879d3589_20261106T020239Z_ri69k4cu/report.md)
- [所用技能](C:/Users/luhang/.codex/plugins/cache/openai-curated-remote/codex-security/0.1.32/skills/security-scan/SKILL.md)

工具返回线程累计用量 11,592,323 tokens（5 个线程、含历史／缓存口径），不能解释为本轮净消耗或用户计费量。

【推测：后续优先级建议】先统一任务页与滚动页的状态／候选差异／失败诊断展示，再打磨摘要输出与故障场景覆盖；随后补齐日志保留、状态维护体验和 MCP SDK 取消绑定。进入内网前另验身份、岗位授权与部署入口。基准准入、跨日调度、552 个既有窗口外差异及 Portfolio 当前契约验收仍是独立领域任务，未以本轮 harness 通过替代。
