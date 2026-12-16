# 服务级观测与生命周期复核

更新：2026-11-06。C48 已确认独立 MCP 调用先作为本机服务级日志保存，不挂靠网页会话或调度任务。本轮同时处理后台线程启动失败、待执行命令取消和网页终止入口绕行问题。

## 已处理的运行时问题

| 实际发现 | 当前行为 |
|---|---|
| 注入线程启动异常后，命令停在 queued，OS 票据仍由本进程持有 | 创建／启动线程失败时释放待执行票据，保存 interrupted 回执；已登记命令仍通过 HTTP 202 返回实际回执，用户核对后显式重试 |
| 关闭未成功启动的线程触发 cannot join thread before it is started | 仅等待已存活且非当前线程的工作线程，未启动或已退出线程可正常关闭 |
| 显式终止任务后，尚未执行的命令仍排队 | 应用服务同时取消本进程等待队列中的该任务命令，保存 canceled 终态和事件；不会执行这些命令 |
| 真实网页停止测试仍未取消命令 | Task API 和滚动 API 的产品入口原先直接写任务状态，现统一调用应用停止服务；滚动入口通过后台通知继续处理后续队列 |

`canceled` 仅用于尚在待执行队列的命令；已经执行中的原生计算仍沿用协作停止与租约核对。滚动页面按后端 queued／running／stop_requested 状态定时读取，并在任务消失或进入人工等待时停止该轮询；旧定时回调不覆盖新状态。前端不判断调度合法性。

原始复现见 [生命周期复现](validation/service_lifecycle_reproduction_20261106.json)。初轮实际 HTTP 只完成任务终止、未取消命令，26 项中有两项失败；原 [失败收据](validation/service_lifecycle_http_20261106/summary.json) 保留。统一产品路由后重新进行实际验证，不以放宽断言处理。

## MCP 服务日志

新增 `harness/service_observations.py`，只负责请求、事件、回执和进程位置核对，不导入模型、Web、调度规则或 MCP SDK。`service_observations.sqlite3` 为独立 schema v1；任务库 v3、会话库 v2 保持各自职责。集中 schema 注册表现在声明三个产品库角色，沿用原有列核验、版本拒绝及升级前快照机制。

| 内容 | 当前保存范围 |
|---|---|
| 请求 | 服务生成的请求 ID、transport、method、工具名、原参数、创建／更新时间和状态 |
| 事件 | 共享 ToolRuntime 的开始／终态、错误及调用标识、参数和结果摘要；协议拒绝和生命周期事件 |
| 回执 | 完成／失败／中断、输出校验状态、返回内容 SHA256、协议清单 SHA256 和耗时；不重复保存完整返回运行图正文 |
| 归属 | 本机服务级；表中没有 owner、session_id 或 task_id，不写入任务／会话台账，也不进入长期经验检索 |

当前覆盖 `tools/call`，包括未开放工具的协议拒绝。握手、工具列表和资源读取尚未写入该日志。每次调用从受理到终态持有独立 OS 票据；另一个实例不会把活跃请求判作中断，原进程退出后可将已释放位置的请求标为 interrupted，不重放工具调用。

正常响应新增 `railway/observation_id`、`railway/persistence_scope=local_service` 和 `railway/persisted_in_service_ledger=true`；保留 `railway/observation_scope=mcp_request` 表示请求范围，以及 `persisted_in_task_ledger=false`。持久标志在终态事务成功后返回。未开放工具的协议错误也带观测 ID。日志受理或终态存储不可用时返回协议错误，不能据此宣称已有完整持久回执；专项测试核对受理失败时未调用读取工具。

独立 SDK 取消到领域 RequestBudget 的绑定仍未接入；服务日志的 interrupted 状态不作为工具已撤销或业务副作用已回滚的证据。本轮不增加企业身份、跨用户权限或自动重试。

## 维护与资产

独立日志归属配置的 harness 运行目录，作为持久资产登记。协调备份在该文件存在时纳入其 schema、摘要及数据库内容；有未结束服务调用时拒绝备份，先核对中断记录。旧备份没有该可选文件仍可校验／恢复。日志未提供自动删除、归档保留期限或网页跨客户端浏览入口。

Windows PowerShell，在产品目录使用本机维护命令：

```powershell
& 'E:/Anaconda3/envs/lh/python.exe' -B -m scripts.manage_service_observations --state-dir data/harness --limit 50
```

`--after` 使用上一页返回的 next_cursor；`--request-id` 查看完整请求和事件。命令要求已有日志数据库，不会在错误目录创建空日志库；核对时可标记已释放进程位置的中断请求。所有操作均为服务日志维护，不授予调度任务归属。

## 验证

| 项目 | 结果 |
|---|---|
| 修改前核心回归 | 178 项通过，106.435 秒；[日志](validation/service_audit_baseline_20261106.log) |
| 最终核心回归 | 190 项通过，107.314 秒；[日志](validation/service_audit_harness_release_20261106.log) |
| 可选 MCP 专项 | 8 项通过，1.142 秒；包含实际 SDK 回调、明确的非法结果／存储故障夹具；[日志](validation/service_sdk_release_20261106.log) |
| 实际 MCP stdio | 七工具、17 项检查通过；12 次工具请求含拒绝路径，关闭服务后重新读取持久回执和事件；[结果](validation/service_mcp_live_20261106/summary.json) |
| 实际 Task HTTP | 26/26 项通过；显式后台线程启动故障、实际人工核验、停止时取消待执行命令和独立人工确认；[结果](validation/service_lifecycle_http_release_20261106/summary.json) |
| 实际滚动 HTTP | 同组 26/26 项通过，终止入口改走滚动 API；[结果](validation/service_rolling_stop_20261106/summary.json) |
| 实际检查点续接 | 13/13 项通过，新增一次实际 L4 生成；复用原真实 L1／快照／L2，实际执行 L3、核验和人工确认；[结果](validation/service_resume_live_20261106/summary.json) |
| 实际日志备份恢复 | 4 项通过；12 条真实请求及其事件在协调备份恢复后相同，无任务／用户归属；[结果](validation/service_observation_maintenance_20261106.json) |
| 其他检查 | 16 项求解器／187 次记录调用通过；五个前端组件和语法通过；实际网页资源与旧入口退役 16 项检查通过 |

存储与进程退出测试使用实际 SQLite／OS 锁／子进程；线程故障和非法返回为明确夹具，未替换真实检索或求解结果。维护验证首次只构造了惰性会话仓储，缺少会话文件，被协调备份拒绝；触发隔离空会话库初始化后完成验证。未放宽备份成员要求。

新数据库、实际调用和确认提交均使用隔离验证目录，未提交产品有效图，未改实验原文件。本轮未下载新依赖。重启后端、刷新网页并重启 MCP 服务后使用新行为；Portfolio、长期保留策略及 SDK 取消绑定仍按既定范围另行推进。
