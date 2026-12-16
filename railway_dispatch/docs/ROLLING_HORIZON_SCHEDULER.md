# 滚动时域调度

## 网页流程

web/workspace_api.py 受理滚动表单，登记后返回 HTTP 202。DispatchService 按工作区串行领取，RollingExecution 使用原生 LangGraph 执行快照、L3 与 L4。候选经程序核验后等待人工确认。后续任务按领取时的已确认版本构造输入。

有效图由 EffectiveWorkspace 和 SQLite 台账管理。显式恢复基准生成新版本，历史仍可查询。聊天和滚动页使用同一个任务组件，恢复、确认、终止与证据均按后端状态展示。[共享工作区及回退](HARNESS_SHARED_WORKSPACE.md)

## 领域和存储

solver/rolling_horizon/ 提供领域调度、状态和归档。ScheduleState 序列化保存冻结边界、累积延误、事件、指标和完整已确认时刻表。项目当前滚动入口接受 FCFS，独立求解器注册与 Heavy 规划保留各自契约。

独立库入口 `RollingHorizonScheduler.handle_disruption` 在冻结历史事件前检查已有快照的车次集合、停站数量、站序和到发时序。无快照的旧版稀疏延误仍可重建。显式传给 `ScheduleState.reconstruct_full_timetable` 的局部覆盖仅用于读取。累计延误以编译后的原始发车秒数为基准，冻结边界采用严格早于事件时刻的到发事件。

普通图使用 SQLite 检查点。滚动引用写入是可选配置，默认内联。协调备份验证检查点引用与摘要，恢复写入独立目录。备份与恢复操作见[状态维护](HARNESS_STATE_AND_ENTRY_GOVERNANCE.md)。

## 输入与状态提交

`POST /api/rolling_horizon/dispatch` 的实际 JSON 示例：

```json
{
  "train_id": "G1563",
  "station_code": "SJP",
  "delay_minutes": 15,
  "time": "19:00",
  "event_type": "sudden_failure",
  "solver": "fcfs",
  "request_key": "local-demo-rolling-1"
}
```

Web 表单由 `RollingExecution._card` 校验，登记时还需非空字符串 `request_key` 作为幂等标识。车次与站码去除首尾空格并转大写，车次必须经过该站。

- `delay_minutes` 须为正整数。零、负数、字符串、布尔值和小数均不受理。
- `time` 表示当前服务日内的事件时刻。网页使用 `HH:MM` 或 `HH:MM:SS`，跨日事件暂不受理。运行图数据自身可使用延伸小时数。
- `solver` 默认且只接受 `fcfs`。事件类型支持 `sudden_failure`、`temporary_speed_limit`、`section_blockade`、`section_interrupt`。事件按节点延误处理，未建模物理限速或封锁时窗。

登记成功返回 HTTP 202、任务引用及 `state_committed=false`。后端通过程序约束及策略核验后产生候选，用户使用任务接口明确确认才提交有效图。失败或尚待确认时继续读取上次提交的有效图。输入校验错误返回 HTTP 400。后台进度、恢复及确认按[工作台接口](INTERFACE_CONTRACTS.md#共享任务工作台)读取。

## 查询、统计与管理

| 接口 | 实际用途 |
|---|---|
| `GET /api/rolling_horizon/state` | 阶段、冻结秒数、出发延误摘要和事件列表 |
| `GET /api/rolling_horizon/query_train/<train_id>` | 当前已提交方案的完整列车到发序列 |
| `GET /api/rolling_horizon/query_station/<station_code>` | 当前已提交方案的车站序列，按数值到达秒排序 |
| `POST /api/rolling_horizon/reset` | 核对 `expected_version` 与 `command_key`，以新版本恢复基准并保留历史 |
| `POST /api/rolling_horizon/save` | 保存当前已提交图，无调整阶段不保存 |

列车/车站查询代码兼容大小写。列车行保留 `delay_minutes` 为到达延误兼容字段，同时给出 `arrival_delay_minutes`、`departure_delay_minutes` 及对应精确秒字段。计算使用秒；分钟只用于显示。累计出发延误为所有节点正出发延误之和，最大出发延误为其最大值；与原始图比较，不将到达与出发混算。完整指标公式见 [METRIC_CONTRACT.md](METRIC_CONTRACT.md)。

`ScheduleState.to_dict/from_dict` 保存完整优化快照及事件详情并深复制。旧状态若声明已有优化图却没有完整快照，反序列化明确拒绝；只有稀疏延误的兼容状态可查询，但不能据此精确恢复独立到发调整。`resolved_at_sec` 当前没有现场观测，保持 `null`；`processing_duration_seconds` 是程序耗时，不能当作服务日完成时刻。

`DiagramStore` 可指定存储根目录，日期必须为实际有效的 `YYYY-MM-DD`。阶段存档使用唯一后缀，重复保存不覆盖前一阶段文件；单文件写入采用同目录临时文件、flush/fsync 和替换，非有限数值写入失败时保留原文件。多文件保存不是数据库事务。基线取原始图；`load_latest` 按文件修改时间选取最新保存，阶段号只用于同时间比较。读取存档与恢复当前 Web 状态是不同操作，当前没有 Web 存档恢复接口。

## 领域库与网页的边界

- 冻结与通过标记来自前版方案时刻，不是现场位置观测。
- 当前 Web 状态使用本机共享持久工作区及执行互斥。客户端归属适用于会话、任务和操作；工作区有效图是共享的。
- 库接口继续允许注册求解器，但“求解后合并冻结事件”可能拒绝一个仍有其他可行解的输入；不能据此证明原问题不可行。成功合并也不继承内层最优性证书。合并前界限、gap及后端状态保存在 `inner_solver_metadata` 诊断字段，不作为合并图证书；拒绝候选的目标值为 `null`。
- 库接口默认 FCFS。公开基础模块不提供完整冻结等式优化、移动预测窗、资源占用、封锁时窗或现场命令执行；上述内容按用户要求后续深化。

## 求解器对比的范围字段

统一接口的输入、输出和项目校验保持一致，顺序规则可以不同。正常结果的 `metadata.order_scope` 当前分别为：MIP `fixed_resource_order`，FCFS `fixed_resource_order_preserve_durations`，最大延误优先 `delay_priority_order`，分层 `fcfs_with_local_fixed_order_optimization`，ILS/ALNS/GA/PSO `candidate_priority_order`。扩展实现使用 `implementation_defined`，具体规则需另行声明。

比较输出包含 `solver_metadata`、`selection_scope=best_returned_candidate_under_selected_criterion`、`order_scopes_differ` 和 `comparison_scope_note`。`order_scopes_differ` 只比较声明标签，不是搜索空间等价性证明。“推荐”表示本次返回候选按所选准则排名最佳，不代表完整 TTR 问题全局最优。
