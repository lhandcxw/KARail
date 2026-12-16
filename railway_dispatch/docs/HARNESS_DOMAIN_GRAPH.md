# L1–L4 领域图接入记录

日期：2026-11-04。下文保留 v3／v4 阶段历史。生产 Heavy 现用 v5，另有滚动和人工核验图，当前范围见[能力矩阵](HARNESS_CAPABILITIES.md)。

后续更新：持久任务／事件、领取和执行恢复已接入独立 TaskExecutor，当前图契约为 v4，L4 使用短摘要契约。查询及停止 HTTP 已提供；共享有效图与人工业务提交仍待接入。下文 v3 实测为历史阶段，最新范围见 [任务执行记录](HARNESS_TASK_EXECUTION.md)。

## 职责与接口

| 文件 | 职责 |
|---|---|
| `railway_agent/orchestration/codec.py` | 版本化阶段结果编码／解码，只恢复白名单字段中的已知 Pydantic 类型 |
| `railway_agent/orchestration/services.py` | 将现有层接口和反馈／准入／候选选择函数绑定为显式依赖；不调用旧完整主流程 |
| `railway_agent/orchestration/dispatch_graph.py` | L1、快照、L2–L4、ARDO、终端 FCFS、候选选择及人工等待的原生图 |
| `harness/runtime.py` | 框架连接、检查点与显式执行；新增可注入图构造器，不导入领域或 Web |

编码保留 AccidentCard、NetworkSnapshot、CanonicalDispatchRequest、EvaluationReport、RollbackFeedback、StructuredOutput 的约定字段类型和时间信息；普通字典与模型字段分开记录。未知模型字段、进程对象、非字符串键和非有限数值拒绝持久化。不使用 pickle 或从检查点内容动态导入类。

领域入口为 `open_dispatch_runtime(database, services, ...)`；services 可由 `DispatchServices.from_engine(engine, snapshot_builder=...)` 绑定既有实例。运行时提供 start、inspect、失败节点的显式 resume 及只读 candidate。调用方须提供执行／业务任务身份和输入／工作区版本。

默认快照构造器沿用当前产品 SnapshotBuilder；它读取当前产品数据。若宿主以后绑定不同的有效图，须同时提供与该版本对应的 snapshot_builder，不能把全局原计划快照与另一套数据混用。本轮真实接线测试使用同一组当前配置数据；一次初始测试因合成车站与真实全局快照不一致而失败，改为一致的产品数据后通过，未为此绕过快照筛选。

## 图的已实现行为

- L1 完整性不足：保留事故卡，持久停在 needs_input，不调用后续规划或求解。
- 信息完整：快照 → L2 → L3 → L4；局部快照构建失败时构建显式全量快照、记录扩大范围提示及原失败原因；全量快照也不可用时进入人工等待。取消／预算异常继续传播，不以 None 绕过快照。
- L4 反馈需要重规划且尚有轮次：回到 L2，复用 L1／快照；逐轮保存 L2–L4 产物和实际反馈诊断。
- L3 返回结构化失败结果：照常进入 L4，由 L4 诊断后回到 L2 重规划／调整求解器，不直接重试 L3。该分支与原 ARDO 语义一致。
- 节点抛出异常、没有可持久化结果：停在原生失败检查点，重新打开进程仅查看。恢复须显式指定与检查点一致的 expected_next_stage；例如 L3 节点异常后可以恢复 L3，L4 节点异常后只恢复 L4。这是计算恢复，不替代上一条领域失败回流。
- 取消／预算异常继续传播，不转换成求解失败或自动触发重规划。
- 自动轮次结束：按既有程序准入和选择函数选择已获准入的历史候选；没有则执行一次终端 FCFS。有成功时刻表才再次经过 L4，否则直接停在人工处理边界；沿用原终端回退语义。
- 候选已准入：持久停在 awaiting_confirmation；终端候选仍未准入：停在 needs_manual。两者都不提交有效图。
- candidate 按明确的历史候选引用读取，并重新核对该记录的准入证据；不将最后一次输出误认为被选中候选，也不重新计算时刻表。

原成功结果构建包含 CaseManager 自动入库副作用。本图不调用该构建器、旧 execute_full_workflow 或提交操作；避免把这些副作用放入可恢复计算节点。原 Web 路径暂未更改。

## 人工、版本及资源边界

人工等待节点已使用原生 interrupt 持久化，但业务确认／修改／接管命令尚未接入。领域运行时拒绝用通用 continue 越过该边界。页面尚未开放对应按钮，不把框架层继续当作提交授权。

检查点契约绑定图版本、阶段编码版本、最大自动轮次和人工边界规则；身份及这些契约变化会拒绝直接恢复。这里只核对调用方提供的版本，不自动计算所有外部数据、配置和代码依赖的指纹；权威工作区及失效规则仍需任务层落实。

宿主负责执行领取、授权、推理资源及 request_scope 预算，阶段在调用前后检查既有协作预算。本轮不实现跨进程任务锁或累计预算台账；不持久化线程、锁、回调和活跃求解器。请求中的未知字段会拒绝，避免把一个未应用的 time_budget_seconds 误当作已生效预算。

## 验证

Windows PowerShell，从 `D:/my-project/railway_dispatch` 使用已安装的隔离环境：

```powershell
$env:TEMP = 'D:\my-project\.tools\harness-tmp'
$env:TMP = $env:TEMP
& 'D:\my-project\.tools\harness-env\Scripts\python.exe' -B -m unittest tests.harness.test_runtime tests.harness.test_evidence_transport tests.harness.test_product_assets tests.harness.test_asset_export tests.harness.test_domain_codec tests.harness.test_dispatch_graph tests.harness.test_failure_routing tests.ttr_acceptance.test_core.CoreTests.test_exact_section_inversion_and_legal_following -v
& 'E:\node.exe' tests/harness/evidence_test.cjs
```

47 项 Python 检查全部通过，包含 18 项领域编码／领域图检查、6 项失败路由检查及此前 23 项。覆盖类型／时间往返、跨进程显式恢复、阶段局部重试、ARDO 轮次上限、拒绝证据、历史候选选择、人工等待不提交及版本冲突。失败路由检查包含新旧流程次序对照、实际 L4 失败分类／求解器排除、FCFS 不排除、耗尽后人工处理及取消不重规划。

本轮实际发现并调整了共享 L4 的失败分支：原分支未填写 failure_type／failed_solver，导致下一轮反馈缺少求解器诊断。现复用既有 _build_rollback_feedback；普通求解器执行错误保留 next_solver 和排除记录，FCFS 错误仍为 replan、不排除 FCFS。该分支也返回真实 PolicyEngine 的失败决策，不调用解释模型。

## 求解器输入范围增量

真实调用观察到 hierarchical 拒绝外部裁剪快照，失败原因为缺少完整事件及边界资源。用户最终明确所有求解器都要经过快照，确认采用“局部调整窗口＋完整边界上下文”；此前排除 hierarchical 的临时方向已被取代。

SnapshotBuilder 保留原有局部列车／车站视图，另附带带版本和 SHA-256 指纹的 SnapshotBoundaryContext。railway_agent/snapshot_scope.py 核对上下文，编译共同模型，产生经过独立检查的 FCFS 边界基线，并冻结局部候选列车、站点及规划时间窗之外的事件。所有求解器收到同一 ProblemSpec 和完整背景数据；hierarchical 使用快照给出的站点窗口，不再因只收到裁剪子图而拒绝。

窗口外冻结参考是经过验证的 FCFS 候选，不是对原计划可行性的假定；原计划自身的项目约束校正与本次事故调整须按既有质量参照区分。快照证据记录背景／候选列车数、可调／冻结事件数、站点及时间窗、边界基线检查和共同约束指纹。程序不会为保留局部窗口删除跨边界资源约束。

本次参考包含事故扰动，552 个窗口外事件与原计划不同；不能将该数字解释为原图错误数或纯事故影响数。用户已确认单列参考差异、继续 harness 仿真验证，后续有效图初始化及人工确认时处理基线准入。当前测试不提交图，不把参考变化自动纳入已发布局部事故处置。

requires_complete_model 仍为适配器输入要求：带完整边界上下文的快照满足它，L2 保留 hierarchical。历史的纯裁剪快照仍不能冒充完整上下文。L2 的范围声明同时进入规划结果和工具证据，L3 文本回退沿用同一共同模型。ProblemSpec 只在执行期传递，返回配置记录其指纹；检查点不持久化计算对象。

默认领域图契约升级为 karail_dispatch_graph_v3，并绑定 snapshot_boundary_v1 及 explicit_full_snapshot_or_manual。v2 已验证边界上下文，v3 进一步收紧显式全量回退及人工分支；旧图契约不能直接按新契约继续。当前迁移不自动为旧检查点补齐边界背景。

用户确认局部构建失败后的自动扩大范围路径。SnapshotBuilder.build_with_fallback 先实际构建局部快照，失败后通过 build_full_snapshot 读取当前完整模型并生成 NetworkSnapshot；scope_expanded、scope_notice、fallback_reason 进入快照和 L2 工具证据。范围扩大包含全量列车、站点和输入时间范围，不保留局部冻结限制；取消／预算异常不触发扩大范围。原 Web 工作流也改为调用此构建入口；若仍无法获得快照则返回失败，不再悄然使用裸全量数据。新版图则持久停在 needs_manual。

8 项新增边界／回退检查使用当前运营数据、实际构建器及实际求解器，无模型或求解器替身；包括共同约束／冻结事件检查、上下文篡改拒绝并进入实际 L4 诊断、缺失调整集合拒绝、完整快照类型往返及实际全量回退。整体 63 项回归通过；最终八求解器三目标 24 个实际组合、v3 的三次真实模型生成及 11 项记录核对通过。候选获得程序准入、持久待确认，说明草稿因不完整 JSON 被拒并采用事实回退；详细范围与原始证据见 [实际验证](HARNESS_LIVE_VALIDATION_20261104.md)。

真实接线检查使用当前配置的列车／车站数据、SnapshotBuilder、真实 L3 FCFS 求解、求解元数据、L4 硬约束检查和 PolicyEngine；事故是明确的合成测试输入，抽取、规划和说明生成为替身。检查中未执行真实模型生成、案例入库或有效图发布，也未验证全部求解器矩阵。前端证据组件既有检查通过，本轮未切换其数据源或进行浏览器视觉验收。

原 LH 环境中的 Flask 首页和证据静态资源再次检查为 HTTP 200；该环境尚未安装 LangGraph，默认 Web 入口没有被新增可选领域图的依赖影响。

【推测：下一步实施建议】建立任务台账、单工作区任务领取与命令校验，绑定权威有效图和持久事件；随后接入人工业务命令、统一提交及 Web／SSE 订阅，最后启用新主编排。每项操作通过对应回归后再向界面开放。
