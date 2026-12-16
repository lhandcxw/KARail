# 共享有效运行图与恢复基准图

更新：2026-11-08，对应已确认 C36／C37。

## 滚动阶段结果引用试点

默认配置使用内联写入。要启用试点，在 `config/dispatch_env.local.yaml` 的现有 `harness` 节下加入以下字段，然后重启服务。

```yaml
harness:
  rolling_stage_references: true
```

启用后，新增滚动执行可将至少 64 KiB 的阶段结果写入同一 `rolling_checkpoints.sqlite3` 文件内的 `karail_stage_artifacts`，以 SHA-256 引用去重。既有内联记录由同一个读路径处理。恢复、确认和备份使用原有任务身份与工作区版本。协调备份和恢复同时核对每条引用的目标与内容摘要。

需要回退写入格式时，将开关改为 `false` 后重启当前版本。之后写入内联格式，已保存的引用仍可查看、恢复和确认。需要交给仅支持内联检查点格式的程序时，可从最新协调备份生成内联恢复副本，保留试点期间的调度状态。目标程序仍须兼容任务库、会话库和流程版本。见[试点验收](validation/rolling_reference_pilot_20261108/summary.json)和[内联回退命令](HARNESS_STATE_AND_ENTRY_GOVERNANCE.md#引用检查点的内联回退)。

后续后台增量已接通主聊天 Heavy，并直接引入 LangChain core 工具组件；最新源码职责和完整主路由实测见 [能力矩阵](HARNESS_CAPABILITIES.md)。本页保留此前工作区增量的收据。

## 已实现行为

- 按 Asia/Shanghai 日期使用 `operating:YYYY-MM-DD` 工作区。首次扰动读取配置基准图；本服务日后续扰动读取上一版人工确认图。原基准输入不覆盖，历史服务日保留。
- 滚动表单由同一任务台账排队，原生 LangGraph 执行 snapshot → L3 → L4 → 人工等待。结构化表单不调用 L1／L2 抽取规划；当前固定 FCFS，L4 运行实际程序规则及事实说明，不调用解释模型。
- 候选不直接更新有效图。网页显示约束检查、PolicyEngine、具体调整说明及完整候选 JSON；人工确认绑定任务修订号、候选摘要和输入图版本。
- 提交前重新验证约束与 PolicyEngine。同一 SQLite 事务更新有效图、任务完成、队列位置和提交事件。重复确认返回原提交；版本或归属不符拒绝。
- 提交后向原生检查点登记回执。已持久提交而回执登记中断时，保留待核对状态；重复原确认命令可补记回执，不重跑求解器。
- “恢复基准图”产生新版本，恢复配置基准时刻表、阶段与冻结视界，保留历史调整及任务。活动任务未完成／终止时返回冲突。恢复动作不认证基准图合法性。

接口当前按单服务日时钟处理，滚动表单不接受 `24:xx`；跨日事故仍待定义。表单延误要求正整数分钟。事故总持续时间与物理注入延误仍沿用既有模型映射，不表述为已完成现场机理建模。

## 数据与模块职责

| 模块 | 职责 |
|---|---|
| harness/workspace_store.py | 基准／有效版本、指纹、原子提交／恢复和回执台账，不承担领域准入 |
| railway_agent/operating_scope.py | 已确认图到共同冻结事件和注入下限的转换 |
| railway_agent/orchestration/dispatch_service.py | 统一解析工作区、登记生产任务、领取队首和分派执行 |
| railway_agent/orchestration/rolling_execution.py | 表单扰动适配、滚动图阶段执行、失败恢复 |
| railway_agent/orchestration/effective_workspace.py | 运行图版本、快照绑定、候选复核、提交及回执适配 |
| railway_agent/orchestration/candidates.py | 读取历史中实际选中的候选，统一摘要 |
| web/workspace_api.py | 共享服务的 HTTP 适配与归属校验，工作台通过统一任务接口读取操作与证据 |
| web/static/rolling_workspace_controls.js | 候选证据、版本绑定确认与终止；恢复沿用网页显式确认区域 |

任务数据库新增 `workspace_baselines` 和 `workspace_versions`。快照选择依据当前图；`boundary_context` 保留完整原基准，`operating_context` 关联确认图及冻结视界。原 ProblemSpec 的计划时刻、停站／区间下限和资源顺序保留；当前图用于过去事件冻结、历史边界及新扰动下限。位置由项目时刻表推定，未接现场观测。C35 的基准差异口径保留。

单 FCFS 分支原先未把共同 `problem_spec` 传给调度器，本轮已补齐并增加真实冻结事件回归。

Heavy 的 `TaskExecutor.service_factory` 在领取后绑定实际工作区版本；主聊天 Heavy 已在后续增量切换并实际通过。**Light／MCP 时刻表提供者、原独立对比／分层调试入口尚未全部统一。**

## 验证证据

最新入口验收覆盖真实后台领取、滚动与人工核验 HTTP、连续扰动、显式恢复及确认。见[2026-11-08 验收汇总](validation/rolling_execution_boundary_20261108/summary.json)。

| 验证 | 收据 |
|---|---|
| 连续扰动、原约束、恢复及历史 | [16 项实际检查通过](validation/workspace_live_20261105_final/summary.json)，真实运营数据、FCFS、LangGraph、SQLite |
| HTTP 与归属／版本控制 | [21 项通过](validation/workspace_http_20261105_release/summary.json)，含断连继续／重连读取、持久排队、原生检查点、确认幂等和恢复 |
| 完整真实 Heavy | [3 次物理生成／298.165 秒](validation/workspace_heavy_20261105_run2/summary.json)；读取确认图、提交、滚动同版查询与恢复通过；草稿被拒绝并回退程序事实，整轮收据保持 passed:false |
| 提交回执补记 | [真实滚动及 Heavy 检查点完成](validation/workspace_heavy_20261105_run2/commit_receipts.json)，无模型生成／求解重放，当前有效版本不变 |
| L1 工作区证据 | [单次实际生成的六项核对通过](validation/workspace_l1_20261105_final/summary.json)，核对当前时刻、工作区来源标识和原引擎知识对象保持 |
| 最终 L4 复验 | [真实生成通过](validation/workspace_l4_20261105_reviewed/summary.json)，61 token，整体 55.646 秒，上限仍为 1024；输入为上述真实 Heavy 选中候选，未重新构造求解结果 |
| 回归与前端组件 | [85 项 harness 回归](validation/workspace_harness_final_20261105.log)及[三项求解器回归](validation/workspace_solver_final_20261105.log)通过；两个 JS 组件检查及脚本语法检查通过 |
| lh 环境 | [依赖安装清单](validation/lh_langgraph_install_20261105.json)，pip check 通过；[原产品首页及任务 HTTP](validation/web_workspace_20261105.json)通过 |

首次 SQL 插入占位符错误、L1 绑定缺少站序索引、HTTP 同秒不同格式误判均保留原失败记录，调整后分别实测。临时目录访问失败的回归改用项目内 TEMP／TMP 重跑，不计入通过数。

真实摘要复述差值触发总延误检查；随后一次触发声明边界拦截，均回退程序事实。另一次虽通过有限检查，人工复核发现无依据的兼容性表述，保留[人工复核记录](validation/workspace_l4_20261105_scoped/manual_review.json)。现将摘要输入收敛为状态与范围，移除易混淆的兼容性字段，增加兼容性结论拦截；数值和差值由程序呈现。最终真实草稿经有限检查与人工阅读核对后通过。该事实不证明任意自然语言语义正确性。

停止监控已由 Heavy／滚动共用；运行中停止先登记，协作式预算信号传入执行，执行退出后才释放位置，不声称原生同步调用立即退出。任务类型领取不会跳过不兼容的队首。

以上调度及确认采用隔离数据库，未提交用户生产运行图。后续主聊天 Heavy 后台切换已完成真实验收，运行中纠正、完整人工方案及滚动恢复也已接入，见 [人工控制记录](HARNESS_HUMAN_CONTROL.md)和 [能力矩阵](HARNESS_CAPABILITIES.md)。本机 cookie 归属不是企业身份认证。
