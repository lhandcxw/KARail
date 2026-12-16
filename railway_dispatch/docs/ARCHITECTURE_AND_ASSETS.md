# KARail 产品架构与运行资产

当前产品由 HTTP 与浏览器适配、调度应用、通用执行机制和铁路领域组成。入口为聊天及滚动工作区。架构、功能与现场适用范围分别见[能力矩阵](HARNESS_CAPABILITIES.md)和[本机验收](HARNESS_FINAL_ACCEPTANCE_20261109.md)。

## 当前代码边界

| 位置 | 职责 |
|---|---|
| web/ | Flask 装配、HTTP／SSE、会话归属、任务及运行图接口。两个页面共享任务组件，按后端动作投影展示人在环。 |
| railway_agent/orchestration/ | DispatchService 持久队列与命令，DispatchStages 装配领域阶段，Heavy／滚动／人工核验图，EffectiveWorkspace 管理有效图和提交。task_workbench.py 提供轻量任务投影。 |
| harness/ | LangGraph 通用阶段运行与检查点、持久仓储、租约及 OS 锁、工具运行、模型观测、记忆和状态维护。依赖注入连接领域操作。 |
| railway_agent/workflow/ | L1 事故卡、L2 规划、L3 求解、L4 约束与 PolicyEngine、失败反馈。 |
| railway_agent/adapters/ | 推理、技能、工具协议及可选 MCP stdio。MCP 服务级观测独立持久化。 |
| railway_agent/grounding/、rag/、memory/ | 事故事实核对、知识检索、会话／工作上下文和已确认经验。 |
| solver/、scheduler_comparison/、rules/、models/ | 铁路数据模型、求解器注册与执行、滚动领域、指标及硬约束。 |
| tests/、scripts/、docs/validation/ | 永久回归、验收 CLI、带基线的原始收据及隔离副本。 |

聊天 Heavy 的正常生产入口直接使用 DispatchStages 与原生 LangGraph。llm_workflow_engine.py 保留显式同步库兼容，供仍依赖该接口的调用方。调度采用共享工作区版本，核验与有效图提交是两个独立动作。

## 依赖方向与工程检查

以下职责按 2026-12-14 产品工作区登记。新增运行模块均从现有项目代码提取，位于 `railway_agent/orchestration/`。

| 模块 | 来源与调用边界 |
|---|---|
| `candidate_records.py` | 原 `candidates.py` 的候选选择、摘要、编码。执行图与 Web 可直接使用。原模块保留检查点读取和兼容导出。 |
| `workspace_state.py` | 原 `effective_workspace.py` 的运营日标识、基准初始化、锁和版本读取。查询端仅在工作区缺失时初始化，确认和重置仍归 `EffectiveWorkspace`。 |
| `timetable_projection.py` | 汇集原 `workspace_queries.py`、`stage_assembly.py`、`effective_workspace.py` 的时刻转换。L1 与快照沿用原始停站属性，查询与 L2 按当前到发时刻重算停站秒数。完整边界仍从基准构建。 |

调度算法经 `scheduler_comparison` 的统一适配器供上层调用。`solver.rolling_horizon.scheduler` 负责组合适配器与指标计算。单个算法不能反向引用适配器或滚动编排。`rules.ttr_validator` 独立校验传入的问题规格和时刻表。只读滚动状态仅加载 `state` 和 `_core`，其余公开对象按需导入。

维护时先运行 [README 的检查命令](../README.md#提交前检查)。`audit_architecture --strict` 以本地 Python 模块为节点，解析函数内导入、相对导入和已登记的延迟导出表，使用现有 NetworkX 依赖计算强连通分量。跨层违规和产品模块循环均导致失败。`scripts/` 与 `tests/` 参与清单统计，排除在产品循环统计之外。任意拼接的动态导入和项目外部调用仍需单独核对。

涉及持久化、版本或操作命令时，按影响范围追加以下验收。使用独立的新输出目录，避免覆盖原始证据。在已安装对应依赖的产品目录执行。

```powershell
python -B -m scripts.validate_rolling_background_live --output .runtime_cache/check-rolling
python -B -m scripts.validate_manual_http_live --output .runtime_cache/check-manual
& ..\.tools\mcp-env\Scripts\python.exe -B -m scripts.validate_workspace_queries_live --output .runtime_cache/check-workspace
& ..\.tools\mcp-env\Scripts\python.exe -B -m scripts.validate_mcp_live --output .runtime_cache/check-mcp --state-dir .runtime_cache/check-mcp-state
```

[上一轮架构复核](validation/architecture_boundaries_20261214/summary.json)记录了候选与检查点、工作区查询与阶段装配两组循环依赖的解除过程，以及旧版 Heavy 检查点的 147 列车读回结果。

## 2026-12-14 调度请求链路

下列模块由 KARail 产品工作区现有实现拆分，版本按 2026-12-14 [源码与验证摘要](validation/dispatch_pipeline_20261214/summary.json) 中的 SHA-256 标识。沿用现有运行数据、权重、工具和持久化格式。

| 代码归属 | 责任边界 |
|---|---|
| `railway_agent/workflow/layer1_data_modeling/card_fields.py` | 从原卡片读取别名、区间和场景信息，在独立字段表上归一化。冲突检测先读取未折叠的证据。 |
| `models/data_models.py` | 秒与分钟往返时校正整秒附近的浮点误差。L0、L3 和工具入口各自保留原有小数秒处理规则。 |
| `railway_agent/agent_context.py`、`agents.py` | 前者构造分类和纠正上下文，后者管理请求预算、会话和路由。追问缓存保留指标、说明、准入和 L4 依据，运行图由调度结果及既有工作区提供。 |
| `web/dispatch_response.py`、`web/stream_events.py` | 前者共享同步和流式调度结果映射。后者处理事件编码、心跳、取消与终态。任务提交及持久化仍由原服务负责。 |
| `railway_agent/workflow/layer3_scheduler.py` | 单路、比较与回退共用适配器构造和参数过滤。停止信号在进入线程池前捕获，组合求解的参数覆盖只作用于本次调用。 |

事故卡对照排除动态生成的 `start_time`。路由测试使用可控分类结果，浏览器测试使用可控应答。实际快照求解、独立约束检查和本机 HTTP 验收范围见上方摘要。该摘要保留合并测试前的文件名和指纹。

### 测试维护

快速检查由 `scripts/check_project.py` 统一选择。原 `test_scheduler_options` 已并入 `tests.harness.test_solver_scope`，原 `test_stream_events` 已并入 `tests.harness.test_evidence_transport`。原有 321 个测试类与方法名组合均保留，新增一项任务回执检查。运行单组检查时请使用合并后的模块名。

`tests/harness/dispatch_fixtures.py` 从本项目 2026-12-14 的调度图与调度服务测试提取，供图执行、失败回路和操作台测试复用。隔离数据库和服务随所属用例清理。重复日志对应关系见[验证记录](VERIFICATION.md)。原始收据、运行状态和研究材料按原用途保留。

### 会话、存储与事故建模

以下模块来自 2026-12-14 KARail 产品工作区，沿用现有数据库表、运行数据和部署权重。检查范围见[验证记录](VERIFICATION.md#2026-12-14-会话与存储边界)。

| 归属 | 本轮调整 | 保留的边界 |
|---|---|---|
| `web/chat_turn.py` | 从 `conversation_api.py` 与 `streaming_v2.py` 提取轮次登记、上下文、回复字段、终态提交和退出清理。 | `ChatRequests` 管理进程内互斥，`ConversationStore` 管理 SQLite 事务，HTTP 和 SSE 各自编码响应。回执失败不撤销已登记任务。 |
| `harness/contracts.py`、`harness/serialization.py` | 冲突异常从任务库移到公共契约。原有持久化、预览编码和可移植副本由序列化模块提供。 | 产品中直接导入 `harness.task_store` 的模块从 19 个减至 1 个。仅 `railway_agent/orchestration/task_storage.py` 装配具体任务库，其他消费者接收实例。工具和测试可直接构造隔离库。 |
| `railway_agent/workflow/layer1_data_modeling/` | `execute` 从 270 行缩至 99 行。抽取分流、跨轮补全、知识核对分别归入已有的 `mixin_extraction`、`mixin_completion`、`mixin_grounding_evidence`。显式事件时间解析归入 `card_fields`。 | 补充轮重新检索合并事实。独立核对输入和候选卡，再检查时刻、场景与时长冲突。 |

### 调度决策、推理适配与求解器比较

2026-12-14 在现有产品模块内合并规则，来源为本项目同步工作流、原生图、本地适配器和求解器比较实现。未新增部署资产、外部依赖、数据库字段或检查点格式。对照范围见[验证记录](VERIFICATION.md#2026-12-14-调度决策与求解器比较)。

| 模块 | 共同规则 | 各入口保留的职责 |
|---|---|---|
| `railway_agent/workflow/dispatch_rules.py` | 每轮保留诊断，按来源顺序合并去重建议。准入后排序，过滤后的下标映射回原始轮次。选择器异常与无准入候选分别处理。 | 同步入口返回从 1 开始的轮次。持久图以从 0 开始的索引记录候选，读取时再次校验范围。终端 FCFS 经 L3 检查与 L4 准入，持久图仍等待人工确认。 |
| `railway_agent/adapters/local_llm.py` | 生成参数、请求预算、停止条件及观测集中在 `_generate_tokens`。工作线程继承调用上下文。 | 普通对话记录截断信息，工具调用解析协议，流式工作线程持有推理锁并处理消费者关闭信号。 |
| `scheduler_comparison/metrics.py` 与 `railway_agent/solver_selector.py` | 参与比较的成功记录须具有相同的非空硬约束指纹。三个延误目标共用字段定义，平均目标使用固定列车集合的平均最大延误。 | 独立比较器以秒计。L3 和比较技能以分钟计，共用相对评分及 Pareto 分析。推荐技能仅在比较成功后按主指标和总延误选取。跨轮选择沿用工作流权重。 |

### 请求预算与任务接口

2026-12-15 在现有产品模块内调整职责，沿用原有配置、运行资产、检查点和 HTTP 路径。见[验证记录](VERIFICATION.md#2026-12-15-请求预算与任务接口)。

- 同步工作流通过 `workflow_budget` 建立请求范围。各阶段用 `check_budget` 检查父子请求中更早的截止时间及取消事件。耗时按单调时钟计算，`workflow_start` 保留系统时间戳。终端 FCFS 求解后、验证后分别检查预算。
- `MultiSolverComparisonSkill` 分为队列生成、依次求解和比较结果汇总。分配每项求解时间时取比较剩余时间和请求剩余时间中的较小值。原有 MIP 30 秒、分层求解 15 秒的启动门槛保留。小规模推荐使用调用方预算，默认 120 秒，上限 300 秒。求解器接收协作式取消信号，原生调用的实际退出时间取决于内部检查位置。
- `web/task_api.py` 保留统一注册入口，按候选、恢复、人工提案、命令、队列、观测和执行分组。人工提案与恢复命令共用排队回执。任务归属、修订号与确认仍由原服务核对。

### 延误指标适用范围

`scheduler_comparison/timetable_metrics.py` 从时刻表计算指标，`scheduler_comparison/metrics.py` 中的 `DELAY_METRICS` 绑定优化目标。计算以秒为单位，L3 和工具比较用分钟。成功记录转换前校验三个目标值，拒绝缺失、负值、布尔值和非有限值。历史 `EvaluationMetrics` 对象中默认构造的零值与显式零值无法仅靠数值区分。

| 目标 | 分钟字段 | 定义 |
|---|---|---|
| `min_total_delay` | `total_delay_minutes` | 所有列车、全部停站的出发延误之和 |
| `min_max_delay` | `max_delay_minutes` | 全部停站出发延误的最大值 |
| `min_avg_delay` | `fixed_population_avg_max_delay_minutes` | 各列车最大出发延误之和除以固定集合列车数，含零延误列车 |
| 受影响列车统计 | `avg_delay_minutes` | 累计出发延误除以受影响列车数，无受影响列车时取零 |

三列车测试中的两种均值分别为 40 秒和 90 秒。新记录按固定集合指标比较，不以受影响列车均值代替。

**跨轮选择**。先执行准入过滤。没有通过的候选时沿用终端回退，仅有一个时直接选取。多个候选中只要一项提供约束指纹，就要求每项的指纹非空且相同。先比较未封顶的目标值，仅对最小值并列者计算二级分数。对各项损失值 x，采用 `100 × x / max(配置基准, 并列组内该项最大值)`，准点率损失取 `1 − 准点率`，基准为 1。六项沿用 `workflow.iteration_weights`，加权和较小者优先，完全同分保留先出现者。新增主指标更差的候选不改变尺度。新增并列候选可能改变二级排序。所有记录均无指纹时沿用旧分母、封顶和加权顺序。

**其他入口**。独立比较器显式排名准则优先，其次为传入的求解目标，最后为默认准则。独立比较器、L3 及推荐技能均以指定延误指标为第一排序键。并列时，独立比较器使用项目综合损失，L3 使用轮内相对评分，推荐技能使用总延误。不同入口的并列首选可能不同。见[验证记录](VERIFICATION.md#2026-12-15-目标指标与并列评分)。

### 跨轮评分、Agent 与建模边界

2026-12-15 在现有产品模块内提取职责。各模块沿用当前工作区的接口、权重与数据，未引入部署资产或外部依赖。核验范围见[验证记录](VERIFICATION.md#2026-12-15-跨轮评分与调度建模)。

| 入口 | 职责与契约 |
|---|---|
| `workflow/dispatch_rules.py` | `iteration_weights` 读取配置，`iteration_score_components` 返回六项加权贡献。该函数用于无指纹历史记录。带指纹记录按上节规则选择。 |
| `railway_agent/agents.py` | 查询在工具调用前后、总结前检查请求预算。工具超时向外传递，普通工具异常按原有格式返回。调度提交前再次检查取消信号，已提交任务仍走独立停止流程。 |
| `adapters/tool_protocol.py` | 只读工具证据保留调用 ID、实参、内容摘要和数据来源。工具权限及参数校验由调用侧和注册表执行。 |
| `solver/problem.py` | `compile_problem` 从 233 行调整为 51 行，分别处理已有问题核验、建模策略、拓扑、事件与区间、资源顺序、股道、车次对间隔及冻结事件。按字段名构造 `ProblemSpec`。 |

允许越行的站点按到达顺序遍历，对每条模型股道记录上一列车的出发序位。若当前序位更小，则同一股道存在逆序。该检查利用每个车次在站内只出现一次的前置校验。模型股道仍沿用项目宏观假设。

### 跨轮诊断与对话发布

2026-12-15 在现有评分、Agent 与 Web 模块间调整职责。新增产品源码 `railway_agent/dispatch_answer.py` 提取自当日本项目 `railway_agent/agents.py` 的 `LLMAgent._heavy_mode`，版本按工作区日期与[源码指纹](VERIFICATION.md#2026-12-15-跨轮诊断与对话发布)登记。无新增权重、知识库或部署依赖。

| 模块 | 职责 |
|---|---|
| `workflow/dispatch_rules.py` | 记录主目标值、并列轮次及二级分数贡献。 |
| `agents.py`、`dispatch_answer.py` | `_heavy_mode` 从 229 行缩至 47 行，负责预算、工作流执行、计时和异常处理。返回值转换模块分别构造补全、失败和成功应答。L3 提供求解器及运行图，L4 提供公开延误指标和准点率。 |
| `web/http_utils.py` | `chat_rejection` 统一判断对话结果能否发布，拒绝时仅转发消息及已有证据字段。 |
| `web/chat_api.py`、`web/conversation_api.py`、`web/streaming_v2.py` | 两个 JSON 入口共用请求处理，保留各自响应字段。JSON 与 SSE 在会话完成前使用同一准入判断。详见[聊天与工具契约](INTERFACE_CONTRACTS.md#聊天与工具契约)。 |

### 同步轮次与求解器推荐

同步入口负责请求、快照与终局处理，`_run_iterations` 管理反馈和停止条件，`_execute_iteration` 记录单轮 L2 至 L4 的阶段耗时和知识上下文。原生图继续管理检查点。两条路径的对照见[本机验证](VERIFICATION.md#2026-12-15-同步轮次与推荐规则)。

两种推荐入口各自保留策略。完整事故卡遇到区间封锁时，规则基线 `SolverSelector.recommend_solver` 先选分层求解。技能 `SolverRecommendationSkill` 在预算低于应急阈值时先选 FCFS。技能的小规模候选比较与规则推荐共用输出组装。比较超时向外传递，普通比较异常转规则。比较无成功候选时返回 FCFS 兜底，此时历史字段 `small_scale_exact` 仍为真，不能据此判定求解成功或最优。估计耗时取自配置。

`compare_strategies` 在小规模实际比较时传递非空 `strategies`，空列表沿用默认四个候选。规则及兜底不受此列表限制。`delay_statistics.recommendation_source` 表示推荐来源。

| 值 | 含义 |
|---|---|
| `comparison` | 从通过比较的成功候选中选择 |
| `no_candidate_fallback` | 无成功且未跳过的候选，返回 FCFS |
| `comparison_failed_fallback` | 有成功候选但整体比较未通过，返回 FCFS |
| `rule` | 规模或预算条件触发规则推荐 |
| `rule_after_error` | 比较抛出普通异常后使用规则 |

同步和原生图共享 `apply_requested_objective`。调用方指定目标时复制计划并覆盖目标，保留原始证据。见[分目标验证](VERIFICATION.md#2026-12-15-分目标求解与推荐来源)。

### 区间注入与参照边界

`DelayLocation.from_incident` 统一校验区间方向、端点和位置编码。L2 的单求解器与实测推荐技能共用 `_incident_delays`，与 L3 采用相同的整秒换算。区间入口和区间编码同时传给求解器，求解器按列车实际相邻站序将延误下限施加于下游站。此链路用输入时长表示延误，未独立模拟限速曲线或封锁起止时窗。

快照先按带注入的 FCFS 方案冻结窗口外事件。L4 在同一约束下移除显式注入下限后生成参照，冻结时刻仍保留。新增最大出发延误取逐节点正差的最大值，详见[区间验证](VERIFICATION.md#2026-12-15-区间注入与参照边界)。人工时刻表和自动调度共用 `objective_minutes` 转换三个目标值。

### 质量参照与累计延误分解

`solver/timetable_diagnostics.py` 的 `validated_closure` 统一计算规范资源顺序下的时刻并调用独立校验。质量门保留原有允许压缩的同约束参照。另在 P_FIXED 且有显式注入记录时，按计划时长下限计算未注入和注入后的传播基线，空注入复用一次计算。冻结时刻可以包含事件影响，因此基础累计含既有边界影响，注入增量不能解释为事故全部损失。分解不参与排序和准入。诊断失败返回不可用，请求超时继续向外传递。见[分解与阈值复核](VERIFICATION.md#2026-12-15-累计延误分解与阈值复核)。

### 2026-12-16 候选校验与请求内复用

L4 和传播诊断共用 `solver.contract.parse_injection_floors`。显式记录必须是列表，每个车次和站码对应唯一已知事件，秒数须为非负整数。旧元数据缺少该字段时，候选仍按空下限校验，分解不可用。缺失记录不能证明原请求没有延误注入。

`use_budget` 每次绑定时创建独立的临时字典，退出时恢复上层绑定。L4 最多保留一组完整通过校验的参照与传播基线，以约束指纹和显式注入记录匹配。指纹包含冻结时刻和规范顺序。允许压缩的参照与保留计划时长的传播基线分开存储。每个候选重新执行硬约束校验、计算出发差值及累计延误，取消和超时检查仍执行。见[验证记录](VERIFICATION.md#2026-12-16-质量参照性能与隔离)。

### 后续架构优化顺序

【推测】以下为技术建议，待实施。

1. 核对历史数据中缺失注入记录与显式空列表的来源，区分历史回放和新方案准入。
2. 核对无指纹历史记录的存量和来源，评估显式标记旧版本记录的可行性。
3. 区分输入的事件持续时长与列车延误下限。引入限速曲线和封锁时窗前，明确区间资源、有效时间和列车位置所需数据。

## 2026-12-14 跨模块复核

| 维护范围 | 当前职责和验证边界 |
|---|---|
| Web 会话 | 停止、纠正和离开会话统一按请求标识登记。无头 Edge 验证三种操作、取消目标、历史终态和请求释放。使用可控 Agent 回复，实际运行浏览器、HTTP、SSE 和隔离 SQLite。 |
| 工具定义 | `railway_agent/adapters/skill_schemas.py` 从本项目 2026-12-14 版 `skill_registry.py` 提取。注册表缓存内部定义，对外发布独立副本。11 个工具定义的有序 JSON 指纹与改前一致。 |
| 滚动状态 | 工作区投影和滚动求解通过 `solver/contract.py` 的 `snapshot_dwell_seconds` 核对完整快照。移除滚动调度器未使用的站码、车次索引和两份区段运行时间缓存。基准发车时刻来自已编译的问题规格。 |
| 统计口径 | `timetable_metrics.py` 提供统一摘要。`metrics.py` 补充分车、分站分布与中位数。HTTP 每份方案汇总一次。显式基准图缺少对应记录时不发布可用指标，未传基准图的旧计数输入继续支持。 |

[本轮复核记录](validation/product_contracts_20261214/summary.json)包含源码摘要、分层检查、回归范围和隔离验收。主环境 290 项通过，跳过的 MCP 模块在独立环境补跑 8 项通过。前端 7 个脚本语法检查和 6 组组件测试通过。本轮未重跑完整 GPU 推理。

滚动调度对照覆盖 24 个合成求解组合及 147 列车数据上的 3 次调用。两次 FCFS 调用分别完成首次求解与状态恢复。另一次 G1215 在 XSD 14:56 注入 300 秒延误，改前改后均因冻结事件与资源排序下限冲突被拒绝。27 次调用的状态、时刻表、目标值及总延误和最大延误均与改前一致，状态比对排除命令耗时。指标另以留存的 Heavy 候选和 100 组固定种子计数样本比对，101 组输出指纹一致。

## 2026-12-14 产品维护

| 优先级 | 维护范围 | 当前执行边界 |
|---|---|---|
| 1 | 求解与约束 | 七个原生适配器共享结果转换。八个入口都先检查站序、资源次序和硬约束，再从到发时刻计算指标。分层算法归属 `solver/hierarchical_scheduler.py`，旧模块转发公开类型与工厂。 |
| 2 | 数据与调度 | 加载停站数据时保留显式字段。L3 分开处理参数装配、执行、回退和排名，分派前传递任务停止信号。当前运行图版本由租约绑定，L4 和人工确认仍分开执行。 |
| 3 | 知识检索 | `railway_agent/rag/knowledge_loader.py` 和 `keyword_retriever.py` 由原 `rag_retriever.py` 拆出。保留原导入路径。关键词与向量检索使用同一份已加载的元数据，返回副本隔离修改。 |
| 4 | Web 与 Harness | 任务索引查询只读取 ID、工作区和状态。详情按任务读取。单项查询冲突不再中断同轮其他任务的刷新。滚动表单、查询和状态由 `rolling_workspace_controls.js` 管理。 |
| 5 | 维护与文档 | 静态导入检查覆盖通用 Harness、产品与维护程序、Web 适配和调度核心。滚动表单契约并入[滚动调度](ROLLING_HORIZON_SCHEDULER.md)，会话生命周期并入 [Web 说明](../web/README.md#会话请求生命周期)。 |

以上模块来自本项目 2026-12-14 工作区，源码摘要、对照结果、运行口径和验证范围见[维护复核记录](validation/product_maintenance_20261214/summary.json)。原 `railway_agent/hierarchical_scheduler.py` 中未接入现行求解路径的七个私有方法已移除。另移除 L1 旧检索、L4 旧说明回退和同步引擎未调用的计时函数。私有方法的外部调用情况待确认。

首次维护时 `lh` 回归 270 项通过，缺少 jsonschema 跳过的 MCP 模块在独立环境补跑 8 项通过。前端 5 组组件检查、Edge 滚动提交至待确认、网页入口 16 项、滚动 HTTP 64 项、人工核验 HTTP 28 项和 MCP stdio 17 项通过。聊天端到端脚本通过 13 项，初始化后计时 979.70 秒。该单例选择 MIP，旧同步流程调用 0 次，测试工作区提交后检查点和台账均完成。未提交生产运行图。

八种求解器与三个目标的合成用例逐项比对了时刻表、非耗时指标、目标值和约束指纹，24 组均与改前一致。另在留存的 147 列车快照上复核 24 组，独立校验均通过，冻结到发差异为零。FCFS、MIP 和分层求解使用原配置，其他五种算法在测试进程中使用 5 秒协作预算。其中最大延误优先、ALNS、GA、PSO 共 12 组以 `FEASIBLE_TIMEOUT` 返回可行解。该结果不能用于比较默认预算下的解质量或推断现场适用性。

在 Windows PowerShell 的产品目录和已配置的 `lh` 环境执行以下检查。静态分析仅覆盖清单中的源码目录，无法判定所有动态导入或外部调用。可选 MCP 测试需在装有对应依赖的环境中单独复核。

```powershell
python -B -m scripts.audit_runtime_assets --strict
python -B -m scripts.audit_architecture --strict --output .runtime_cache/architecture.json
python -B -m unittest discover -s tests -t .
```

## 文件处理原则

按当前配置、源码、维护命令与持久状态引用核对用途。运行资产、用户数据库、复现材料与历史证据分别维护。移除一次性测试前，先核对覆盖与保留位置，再复跑合并后的入口。[运行资产总表](../../RUNTIME_ASSETS.md)

## 产品数据与权重

| 资产 | 当前位置 | 版本／验证规则 |
|---|---|---|
| 基础模型 | 工作区 `qwen/` | 原配置不变；本轮不移动大型基础权重 |
| 嵌入模型 | 工作区 `models/bge-m3/` | 原配置不变 |
| L1 部署适配器 | 工作区 `models/adapters/v5-20260715-104144/checkpoint-150/` | 配置、safetensors 及 additional_config 与原训练检查点逐字节一致 |
| QA 部署适配器 | 工作区 `models/adapters/v7-20261005-183859/checkpoint-162/` | 同上；不复制优化器、调度器和训练状态 |
| QA 原文核验 | `knowledge/domain_qa/` | 两个运行证据成员、15 个原始来源；独立 manifest，记录原导出指纹与原文哈希 |
| L1 参考快照 | `data/grounding/l1_reference_v1/` | 五源文件和哈希清单；保留原 grounding 语义 |
| 运营参考数据 | `data/plan_timetable.csv`、`stations.json` 等 | 当前数据加载器使用；不与冻结 L1 快照静默合并 |
| Portfolio 发布数据 | `knowledge/portfolio/published/v2/` | 运行推荐链路使用，虽然位于 published 目录仍须保留 |
| 用户历史与入口观测 | `data/chat_history.sqlite3` | conversations／turns、request_events 及 operations／operation_events；用户持久状态，不移动／清空；升级前单库快照保存在原库旁 |
| 任务与运行状态 | `data/harness/` | tasks.sqlite3 保存任务、纠正、人工方案、工作区及 memory_episodes 已确认经验；memory_vectors 为可重建缓存，不能据此删除整库。Heavy／滚动／人工检查点独立保存，协调备份 |
| 检索索引 | `knowledge/indexes/embeddings/` | 可由相应工具重建，删除后不能据此宣称检索效果与时延不变 |
| 本机身份与 TLS | `certs/` 及有效配置指定路径 | 保留私钥和证书，不归入共享调试材料 |

路径基准：配置中模型和语料相对路径通过 `_project_path` 按工作区解析；`data/` 等模块内路径按产品目录解析。迁移已同时更新默认 L1 路径和本机 L1／QA 路径；运行中进程仍需重启后读取新配置。

QA 运行目录不带入训练集、训练导出格式或样本审计文件；原训练语料仍留在研究目录。来源快照中的 raw_path 结构原样保留，以使 VerifiedQARetriever 继续校验每个原始文件。新 manifest 的范围是 runtime_evidence_only，不冒充原训练导出清单。

L1 参考迁移时发现股道数过时。用户随后确认以当前运营数据为准，修订 operating_track_counts_20261104 已将安阳东相关记录由 4 对齐为 7、杜家坎线路所别名记录由 4 对齐为 0。其他参考事实未变，清单保留原指纹并记录当前权威字段来源。检查参考文件及实际加载结果与运营数据一致的永久回归已加入；这些数值只描述当前项目数据，不作为现场站场信息的独立核验。

该修订的 [验证记录](architecture/track_count_alignment_20261104.json) 包含三个字段变更及 882 组 grounding 修改前后结果摘要。原迁移记录注明其对应股道数修订之前的版本，不覆盖历史测试结果。

会话数据库保留配置指定位置，持久任务与检查点现归属 `data/harness/`。【推测：后续建议】将可变用户状态统一归属到独立运行目录；迁移需处理活动连接及恢复，不能直接复制／移动正在使用的 SQLite 文件。本轮不实施该调整。

## 可复查的盘点与验证

- [有效运行资产清单](architecture/runtime_assets.json)：有效配置根路径、存在性及用途；本轮必需根无缺失，没有指向旧 datasets／output／experiments 的运行根。
- [源码模块盘点](architecture/module_inventory.json)：仅扫描产品代码及永久工具／测试，排除实验和 docs 历史副本；静态导入数和无入边候选不等于运行时全依赖图或可删除清单。
- [迁移与一致性检查](architecture/asset_migration_verification.json)：882 组 grounding 对照，15 组 QA 检索对照，阻断旧目录读取的冷启动检查；不包含真实模型生成。
- [部署权重迁移记录](architecture/model_asset_manifest.json)：原路径、部署路径、文件大小及哈希。实际部署目录也保留 `models/adapters/manifest.json`。

本轮扫描范围内没有完全相同的非空 Python 源文件；不据静态未引用就删除旧模块。无静态入边可能是 CLI、动态加载或外部接口。实验原文件和研究原始数据均未删除。

首次整理的 22 项 Python 检查通过，股道数对齐后加入一致性检查，当前 23 项全部通过，覆盖持久运行时、失败证据、产品资产、导出工具及既有区间次序约束；前端组件和 JS 语法检查在首次整理中通过。冷启动在拒绝旧 datasets／output／experiments 文件读取的条件下完成 Flask 首页、静态资源、QA 哈希、L1 数据和适配器配置／张量头检查。没有执行完整模型调度、全部求解器矩阵或浏览器视觉验收。

初次 L1 初始化检查曾触发操作指南的本地嵌入权重加载，未进行模型生成。永久隔离测试随后显式替换该检索构造器，只验证目标数据和依赖边界。一次对照脚本因从工作区根目录运行无法导入产品包，改从产品目录运行后完成。
