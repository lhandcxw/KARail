# 运行中纠正与完整人工时刻表

2026-11-06 当前v5人工接管实测：同一浏览器任务自动耗尽后进入needs_manual，未调整完整模板被拒绝，真实FCFS参考完整方案被接纳为human候选，网页单独确认后更新隔离有效图；历史说明、提交版本及G1215逐站对照实际可查看。[同库复核20项](validation/release_acceptance_20261106_r2/takeover/readback_summary.json)、[浏览器13项](validation/release_acceptance_20261106_r2/takeover/browser_receipt.json)。测试包含明确的自动求解器不可用故障、提交后观察器读冲突及只读历史服务恢复；原失败报告保留，未重复提交。集中人工交接失败摘要仍待工作台完善。

2026-11-06 后续更新：恢复与人工核验 POST 改为 HTTP 202 和持久命令引用，结果从命令详情读取，显式继续同时核对任务和命令修订号。本文保留同步接口阶段记录，当前接口见 [后台人工命令](HARNESS_BACKGROUND_COMMANDS.md)。

更新：2026-11-05。对应已确认 C05、C20、C31、C40、C41；当前入口为本机网页，项目内人工确认提交。

## 运行中纠正

`POST /api/dispatch/tasks/{task_id}/correct` 接收 `expected_revision`、`command_key`、`user_input`，以及可选 `optimization_objective`。省略目标字段时沿用原显式目标；显式传 null 时重新根据原文识别。原始事故描述和纠正原文分别保存，不拼接后覆盖原文。

后端先登记 `task_corrections`，将旧任务置于 `stop_requested`，保留执行位置。旧执行实际退出后，旧运行标记为 `superseded`，新输入版本入队并建立新的运行标识。旧检查点、事件和失败原因继续保留；旧租约不能给新版本写入结果或提交候选。显式终止会取消待应用纠正。

新版本重核 L1 及下游。已完成的 L1 事故卡可以作为新输入的上下文；取消发生在 L1 检查点之前时，分别读取历史原文重建上下文。历史版本仍全部留档，首版活动上下文最多 64 条、每条最多 8000 字符；动态压缩未实现。仅修改目标时的更细粒度失效范围也尚未单独开放。

取消采用协作式信号，不声明底层推理或求解可以立即退出。进程退出时仍未应用的纠正保留在台账；重新打开页面先显示恢复摘要，后端返回 `apply_correction`，用户确认继续后才启动新版本。

## 人工方案

已确认首版输入形式为完整结构化时刻表。可从 `GET /api/dispatch/tasks/{task_id}/manual-template` 获取当前模板，输入示例结构如下；示例只说明字段，不代表有效方案：

```json
{
  "schedule": {
    "G1215": [
      {"station_code": "XSD", "arrival_time": "14:56:00", "departure_time": "15:00:00"}
    ]
  },
  "resource_orders": null
}
```

实际提交必须覆盖模型中的完整车次和站序。每行只接受 `station_code`、`arrival_time`、`departure_time`；原始时刻、延误量、指标、约束与工作区版本由后端生成，不能由客户端声明。可选 `resource_orders` 接受资源到车次顺序的映射，仍经同一宏观约束校验。

`POST /api/dispatch/tasks/{task_id}/manual-proposals` 接收 `expected_revision`、`command_key` 和上述结构的 `proposal`。只对无活动计算的 `needs_manual`／`awaiting_confirmation` 任务开放；事故卡或网络快照缺失时先补全事实，不以人工提交绕过快照。

验证使用原任务网络快照、完整边界上下文、当前图时间下界和原基准约束，重算指标，执行现有 TTR 验证及 PolicyEngine。快照范围的边界参照仍由实际 FCFS 生成；人工输入本身不会被求解器悄然替换。原始输入及每次核验结果存入 `manual_proposals` 和独立原生阶段图。

无效方案返回 422 和真实诊断，保留原候选。有效方案建立新的人工候选运行与输入版本，旧自动候选留档；返回 `accepted` 表示核验通过、等待确认，不表示有效图已更新。确认仍走原 `/confirm` 命令，绑定用户、任务修订、工作区版本及候选摘要，并重做程序验证和策略核对。人工方案的来源明确标为 human。

核验中断时，`GET /api/dispatch/tasks/{task_id}/manual-proposals` 展示未收口记录；用户核对后以同一命令标识及原输入显式继续。更换输入须使用新命令标识。核验期间显式终止或任务版本变化会阻止候选接纳。

## 展示与恢复

聊天页与滚动页共用`dispatch_tasks.js`的任务操作与证据组件。默认实例继续订阅会话，`KARailTasks.createViewer({containerId,idPrefix,publishStages,onTask,onError})`创建独立实例，通过`watchTask(task_id)`订阅明确任务；`clear()`只清理该实例的订阅和图表。滚动适配器不再重复实现候选准入展示、确认、终止及队列核对，操作统一提交现有`/api/dispatch/tasks/...`命令。后端恢复节点、修订号和候选摘要核对保持原职责。

`GET /api/rolling_horizon/state`保留`pending_task`与`workspace_blocked`的既有含义，新增所属客户端／工作区的`task_panel`：优先展示活动任务，否则展示最近创建的任务，`panel_context`区分active／recent。历史展示不占用工作区位置。完整任务查询的`input_revision_supported`用于隐藏现阶段不支持的滚动自然语言纠正；该字段不代替命令端授权和契约检查。

两处面板均提供原始任务事件入口，读取现有events分页接口；返回`next_cursor`，单批有界，不声称首批包含任意长任务的全部历史。实际浏览器案例确认后仍可读取此前L3故障事件、已提交历史说明和逐站到发对照。模板在浏览器中包含147列车，工作区刷新保留未提交草稿；本轮浏览器未提交完整人工方案，实际人工核验／确认由独立HTTP20项验证，见[本轮证据](validation/shared_workbench_20261106/summary.json)。

前端只采集输入、发出明确命令和展示后端结果。`GET /api/dispatch/tasks/{task_id}/candidate-view` 在后端读取候选及任务输入版本，生成运行图与时刻表展示契约；前端不选择求解器、不计算准入、不推断恢复节点。历史候选不冒充当前有效图。

人工等待页自动读取`GET /api/dispatch/tasks/{task_id}/handoff`，其他候选／历史页面通过“查看自动流程诊断”读取。后端`karail_handoff_summary_v1`关联当前任务修订号、来源执行身份／工作区版本、来源流程契约及完整记录SHA-256，区分`task_state`与历史`source_status`。显示实际L2规划列表、L3执行报告、L4策略／反馈、终局回退和已有建议；规划列表不等于所有求解器都实际执行过。没有记录的验证或PolicyEngine结果保留null，不写成不通过。

摘要最多展示最近6轮，每轮最多8个规划求解器，文本及建议使用有界预览。默认先在数据库内筛选所属任务的非人工、非滚动自动执行，再限量读取最新一条；较多人工历史不会遮蔽仍保留的自动来源，也不会为此次查询解码这些完整人工输入。`GET /api/dispatch/tasks/{task_id}/handoff/source?run_id=...`按所属任务核对明确执行标识后返回完整原生记录，摘要自带该地址。源记录只接受已实现的v4/v5格式；本轮实际核验v5。该读取函数不启动模型、不调用invoke／resume，不授予恢复、迁移或提交资格，执行时的严格契约检查保持不变。

诊断正文先展示后端`task_status_label`，历史自动来源同时标明来源输入版本。`execution_error`来自当前任务台账，不与历史求解错误混为同一来源，最多400字符并附`execution_error_truncated`；完整异常仍保存在既有任务台账。恢复接口同样提供`display_text`，组合任务异常、检查点异常、已保存阶段和后端原有恢复选择，前端只展示。真实受控滚动L3基础设施故障后，HTTP命令从L3继续执行实际FCFS／L4，快照节点未重放、有效图未自动更新，见[本轮汇总](validation/diagnosis_continuity_20261106/summary.json)。初始化故障无检查点的分支由明确台账夹具检查，不作为真实模型加载故障的实测结论。

前端通过订阅标识及任务修订号丢弃晚到摘要，保留候选说明。真实历史检查点／命令的来源摘要及完整数据核对18项、浏览器12项通过；另有本轮真实FCFS／人工核验／确认HTTP20项通过，见[汇总](validation/handoff_commands_20261106/summary.json)。这些读取测试没有重复前轮模型推理。

Heavy 按原生检查点恢复。滚动任务现在也支持核对摘要后继续失败节点；已有快照保留，不为恢复重新调用模型。人工方案采用独立的 `manual_checkpoints.sqlite3`，与任务、纠正和人工核验台账一并作为用户状态备份。

## 验证依据

- [真实推理纠正](validation/running_correction_20261105_run2/summary.json)：10 项通过，5 次实际生成、413.191 秒；在真实 L2 生成期间登记纠正，旧运行退出后新版本完成求解与 L4 准入。
- [事故卡事实复核](validation/running_correction_20261105_run2/facts_reverified.json)：持续时间从 5 改为 8，地点、车次、事故类型、场景和发生时间保留，七项核对通过；没有追加生成。
- [完整人工方案](validation/manual_timetable_20261105_run1/summary.json)：12 项实际检查通过，包括无效方案拒绝、人工候选、单独确认及原生图完成。
- [人工方案实际 HTTP](validation/manual_http_20261105_final/summary.json)：14 项通过，包括跨客户端拒绝、修订号、幂等、核验记录、后端运行图／时刻表及提交收口；未初始化模型。
- [滚动恢复](validation/rolling_recovery_20261105.log)：显式注入一次基础设施异常，恢复时执行实际 FCFS／L4，已有快照未重放，也未初始化模型。
- [人工故障续接与接管](validation/manual_recovery_takeover_20261105.log)：实际数据与约束；包含明确标注的求解器依赖异常和核验基础设施异常，不将这些条件称为自然发生的故障或新模型调用。

首轮真实纠正已成功取消旧运行，但新运行因未登记 `prior_user_inputs` 而进入恢复等待，原[失败收据](validation/running_correction_20261105_run1/summary.json)保留；补齐契约并添加回归后完成上述第二轮。一次服务测试的旧断言放错方法导致夹具错误，已移回原方法并通过复验。

以上运行采用隔离数据库，没有提交用户生产运行图。岗位认证、长期上下文压缩、生产 token／成本总账、跨日调度和独立旧调试入口的统一继续保留在能力矩阵中。
