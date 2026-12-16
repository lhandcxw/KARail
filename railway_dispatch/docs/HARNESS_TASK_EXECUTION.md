# 持久任务、MCP 核验与 L4 摘要契约

历史阶段：2026-11-04 的任务底座记录，包含任务台账、工作区执行领取、持久阶段事件、显式恢复及查询／停止接口。后续已接入共享有效运行图、人工确认和主聊天 Heavy 后台入口；当前能力及未接入事项见 [能力矩阵](HARNESS_CAPABILITIES.md)。

## 持久化职责

| 存储 | 职责 | 当前状态 |
|---|---|---|
| data/chat_history.sqlite3 | 既有会话、归属、原始输入、回复与请求状态 | 保留，未清空或迁移 |
| data/harness/tasks.sqlite3 | workspaces、tasks、task_runs、task_events | 新增；产品实际查询已建立空库 |
| data/harness/checkpoints.sqlite3 | LangGraph 原生阶段检查点 | TaskExecutor 按运行标识写入；本轮实际任务测试使用隔离目录 |
| data/harness/locks/ | 工作区 OS 执行锁 | 执行时持有；文件存在不代表锁仍被持有 |

tasks.session_id 与 owner 关联现有会话；input_version、run_id、workspace_version 分开保存。会话与业务任务不是同一对象，跨库引用不是数据库外键。harness.state_dir 是本机产品配置项，默认 data/harness；业务数据和检查点应一起保留，不能按缓存清空。

当前 workspaces 表保存标识、版本和活动任务位置，不包含已提交运行图。用户已确认下一步让 Heavy 与滚动模块共享持久有效工作区；后续任务使用上一版人工确认提交的图，滚动模块作为适配入口。当前测试版本绑定来自明确传入的数据指纹，不代表这项共享提交已实现。

## 模块与边界

| 模块 | 职责 |
|---|---|
| harness/task_store.py | SQLite 业务状态、FIFO 领取、请求去重、阶段事件游标、版本／归属核对与执行令牌 |
| harness/ownership.py | 工作区 OS 文件锁；未取得锁时拒绝执行或恢复 |
| railway_agent/orchestration/task_executor.py | 将已领取任务绑定真实领域图，登记阶段事件，保存候选指纹和等待状态；不依赖 HTTP |
| railway_agent/orchestration/task_storage.py | 产品存储路径及懒初始化；不加载模型或图 |
| web/task_api.py | 沿用本机客户端归属的任务／事件／检查点查询与显式停止 |
| railway_agent/workflow/l4_summary.py | 有界摘要解析、程序明细合成及既有事实检查；不决定候选准入 |

新任务通过请求键去重；重复键配不同内容拒绝，JSON 字段顺序不改变同一内容的判定。工作区 FIFO 按持久插入顺序，不依赖可跳变的墙钟时间。任务等待补充、人工处理、确认或恢复时仍占工作区位置；后续任务不能领取。运行中停止先登记 stop_requested，实际执行退出后才释放；已在等待边界或排队的任务可明确终止。当前没有 completed／人工提交的快捷方法。

事件与任务状态在同一 SQLite 事务中更新。图检查点与业务台账为不同数据库，不声称跨库原子提交；崩溃后需要核对实际检查点，不能只根据台账猜测已完成。TaskExecutor 支持检查点已达人工等待、台账未收口时的状态核对，不将通用恢复当作批准。

创建 TaskStore、查询任务或事件不自动恢复计算。执行器取得 OS 锁后发现遗留 running／stop_requested，会转 recovery_pending 并保留工作区位置；用户明确继续时核对实际阶段和版本，旋转执行令牌后恢复。过期令牌不能追加事件或改写任务。OS 锁不可取得时不删除文件或强制抢占。

## 已开放 HTTP 接口

| 接口 | 行为 |
|---|---|
| GET /api/dispatch/tasks?session_id=… | 当前客户端的任务列表，可按会话过滤 |
| GET /api/dispatch/tasks/{id} | 任务、原始输入、运行关联和结果摘要 |
| GET /api/dispatch/tasks/{id}/events?after=… | 从持久序号补取事件 |
| GET /api/dispatch/tasks/{id}/execution | 核对真实检查点的已存阶段、下一节点及人工等待；不构造模型服务 |
| POST /api/dispatch/tasks/{id}/stop | 显式登记停止／终止；运行中不立即释放执行位置 |

使用既有 rail_chat_client 归属隔离及同源检查，不将本机 cookie 机制表述为企业账号／角色认证。检查点读取要求启用 LangGraph 的解释器；原 LH 下普通任务查询仍可使用。没有开放创建 Heavy、通用继续、人工候选提交或批准按钮；这些须与共享有效工作区及业务命令一起接入。

## L4：摘要与确定性明细分工

旧 Prompt 要求逐车逐站复述到发变化并生成比较明细，已观察到 1024 token 截断。现在只要求生成 overview 与 review_points 两字段 JSON；前者上限 180 字，后者最多三条、每条 60 字。1024 token 上限保持不变。重复字段、不完整 JSON、额外字段、长度／类型不符及越界的因果／最优性声明被拒绝。

指标、到发时刻和比较明细仍从程序事实生成；摘要放在逐车表格之前，再对合成结果运行原有时间、数字、车次、比较、引用与结论校验。未删除事实检查，模型不评分、不改变 PolicyEngine。失效摘要仍回退程序事实说明。已移除不再调用的旧宽松解析器及其默认评分路径。

图契约升级为 karail_dispatch_graph_v4，绑定 l4_compact_summary_v1；v3 历史检查点不能直接按新契约继续。字段与有限事实校验通过不等于任意自然语言语义都已证明。跨场景模型表现【未经验证】，本次输出观察基于模型行为观测总结。

## MCP 的实际结论

现有 railway_agent/adapters/mcp_server.py 实际可用：五个只读查询工具及两个检索工具，输入／输出 Schema、结构化内容、白名单和调用元数据均已核对。新增 requirements-mcp.txt 对齐现有独立 MCP 环境中的 mcp==2.2.0；实际协商协议为 2025-11-25。无需为了图编排把所有进程内阶段改为 MCP RPC。

MCP 可作为后续外部工具边界，现有服务适配器继续承担 L1–L4 连接。当前 MCP 查询使用配置加载的数据；其 contract_sha256 标识工具契约，不是有效运行图版本。共享工作区接入后还需统一数据提供者及版本关联，不能把接口 Schema 通过当作数据版本一致的证明。现有 MCP 没有调度提交或停止工具。

参考：[MCP 工具协议](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)、[LangGraph 持久化](https://docs.langchain.com/oss/python/langgraph/persistence)。前者描述工具接口，后者区分检查点与跨运行存储；本项目关系台账的具体表和事务由产品实现。

## 本轮实际验证

| 检查 | 实际结果与证据 |
|---|---|
| 完整排队任务 | [8 项核对通过](validation/task_execution_20261104_run1/summary.json)；3 次物理生成，311.006 秒；持久待确认，第二任务排队，13 项持久事件 |
| L4 主路径 | 同次完整任务中实际生成 148 token／79.734 秒，grounded_summary；摘要及程序明细检查通过，上限仍为 1024 |
| 最终摘要 Prompt 复验 | [独立真实 L4 调用通过](validation/l4_compact_20261104_final/summary.json)，179 token／91.918 秒；输入为既有真实 L3 产物，重新执行实际 L4 与本地模型，无求解结果替身 |
| 真正进程退出／显式恢复 | [9 项核对通过](validation/task_recovery_20261104_run1/summary.json)；子进程在 L3 阶段被实际结束；保留 L1／快照／L2；仅恢复 L3／L4，新生成 1 次，117 token／61.943 秒 |
| 恢复前查看 | [实际恢复摘要](validation/task_recovery_20261104_run1/recovery_summary.json)；进入 recovery_pending，查看前未导入 torch；同一任务／运行／输入／工作区标识 |
| MCP stdio | [7 工具、11 项检查通过](validation/mcp_live_20261104_run2/summary.json)，含实际检索、资源读取、Schema 及非法输入拒绝 |
| 读工具与 Heavy 并行 | [时间记录重叠](validation/task_execution_20261104_run1/mcp_overlap.json)：MCP 完成时间在实际任务开始与等待确认之间。稍后的直接状态读取已在等待确认，不能冒充当时仍在 running |
| 实际任务 HTTP | [10 项通过](validation/task_http_20261104.json)，包含原文、归属、游标、停止落库和跨站拒绝 |
| 真实检查点 HTTP | [5 项通过](validation/task_checkpoint_http_20261104.json)，读取恢复后的实际检查点，未导入 torch，其他客户端拒绝 |
| 原 LH 产品环境 HTTP | [首页、证据脚本及新任务查询均为 200](validation/web_tasks_20261104.json)，临时服务随后关闭 |

单元回归另行统计，包含已有明确的确定性替身；不把回归数量当作实际模型调用次数。上述功能验收使用实际模型、求解器、SQLite、OS 锁、MCP 子进程和本机 HTTP。事故仍为明确测试输入，不是现场事故记录。所有运行均未提交运行图或插入案例。

[76 项回归](validation/harness_task_v4_regressions.txt)通过；新增检查覆盖实际 SQLite／进程锁及使用实际运行事实的摘要校验。前端既有证据组件检查通过；本轮没有把未接入的 Heavy 创建、恢复批准或提交动作放入界面。

首次摘要试验因比较字段类型拒绝，第二次因全局摘要被误归最后列车而拒绝；修正分段后完整实际任务通过。初次退出恢复曾因 OS 锁尚未可取而拒绝；检查实际释放后继续原检查点，没有重跑上游。保留 [首次错误](validation/task_recovery_20261104_run1/initial_recovery_error.log)。继续脚本曾误截断子进程 stdout；已改追加，原始阶段事件、物理生成记录及 SQLite 检查点保留，但不声称该次子进程 stdout 完整。

当前结果支持本次分工与恢复路径，不是统计性能评测。新旧耗时不构成通用提速比例，人工方案解析、项目提交和共享有效图连续任务仍需分别验收。
# 2026-11-05 续接

本页保留 v4 任务底座及其历史实测。共享持久运行图、滚动原生图、人工确认及恢复基准图的新入口见 [共享工作区记录](HARNESS_SHARED_WORKSPACE.md)。主聊天 Heavy 后台入口已完成真实验收，见 [能力矩阵](HARNESS_CAPABILITIES.md)。

