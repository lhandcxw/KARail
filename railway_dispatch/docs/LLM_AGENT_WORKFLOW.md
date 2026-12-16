# 产品工作流

## Web 入口

JSON 与 SSE 聊天经 IntentRouter 分流。Light 查询与对话使用已有工具和检索，并按查询绑定有效图版本。Heavy 登记持久任务后，由 DispatchService 领取和执行。滚动表单在同一工作区队列中登记，人工核验和恢复使用有回执的后台命令。网页会话和事件由持久会话／任务台账维护。

## 领域阶段

| 阶段 | 输入与职责 |
|---|---|
| L1 | 原始输入和必要的前轮事故卡。构造事故卡、核对时空和列车事实，必要时等待补充。 |
| 快照 | 基于任务领取版本构造局部调整窗口和完整边界。局部构建异常可显式尝试全量快照。 |
| L2 | 事故卡、快照和反馈进入规划。输出求解器、优化目标和来源证据。 |
| L3 | 求解器共享快照约束。返回候选及指标，结构化失败由 L4 生成反馈。 |
| L4 | 项目硬约束和 PolicyEngine 决定准入。准入后解释经过事实检查，必要时展示程序事实说明。 |

原生图组织阶段、反馈、重规划、终局 FCFS 和人工等待。检查点继续使用后端给出的节点与恢复摘要。即使终局使用 FCFS，候选也须通过项目核验和明确的人工确认。相关契约见[任务执行](HARNESS_TASK_EXECUTION.md)及[人工控制](HARNESS_HUMAN_CONTROL.md)。

## 工具、记忆与边界

L2 注册七个工具，分别为 query_portfolio、query_similar_cases、assess_impact、quick_line_overview、get_train_status、query_timetable、check_impact_cascade。程序预查询与模型调用的主体分别记录。候选工具证据可按轮次追溯，L2 不执行最终求解。

L2 可读取已确认经验的混合检索结果，保留本次事故事实和任务绑定的有效图。独立 MCP 仅开放查询及检索工具，并记录服务级事件。兼容同步库接口与产品持久编排的职责见[架构](ARCHITECTURE_AND_ASSETS.md)及[接口](INTERFACE_CONTRACTS.md)。
