# 统一产品入口与冗余实现清理

更新：2026-11-05。C47 已确认删除旧调试入口及核对后的冗余代码，取代 C46 的旧交互保留要求。KARail 的 L1–L4、ARDO、求解器、快照和 PolicyEngine 保留原职责。

## 已完成的整理

1. 删除旧直接调度、独立算法对比、逐层工作流和 L1 调试共九个 HTTP 接口：`/api/dispatch`、`/api/agent_chat_with_comparison`、`/api/scheduler_comparison`、`/api/preprocess_debug`、`/api/workflow/start`、`next`、`status`、`continue`、`reset`。原路径返回 404；不会将旧请求自动转换为新的调度任务。
2. 删除两个旧页面面板、导航、专用表单数据、前端控制函数和样式。智能调度会话、持久任务操作、运行依据及滚动工作区继续保留。
3. 将 JSON／SSE 聊天 HTTP 适配拆入 `web/chat_api.py`，通过提供者函数注入共享 Agent 和原始图读取。`web/app.py` 从整理前 1875 行收敛至 610 行；该行数包含本轮路由迁移和旧实现删除，不作为功能或性能指标。
4. 删除旧比较器构造函数、无调用的连通性辅助函数，以及仅服务于旧直接调度入口的启动期调度器／技能构造。实际领域求解和技能注册由原应用服务继续使用。
5. 删除调试执行观测钩子和历史仓储中的新建／写入方法；`GET /api/operations` 及详情接口仅保留归属化只读历史。保留数据库表、迁移契约和现有用户记录，不执行删表或状态清空。
6. 删除旧 `tests/harness/test_operation_api.py`，改为 `test_operation_history.py` 覆盖历史可读、客户端归属、写入拒绝和旧入口缺失；永久测试新增实际产品装配检查。`validate_state_restore_live.py` 改用产品 JSON 查询与请求观测，不再调用退役调试接口。

`railway_agent/session_manager.py` 仍由 Agent 读取／更新会话状态；`scheduler_comparison/` 仍由 L3、调度适配与指标模块调用。两者不因旧页面移除而删除。模型、知识、运行数据库、原始数据、实验文件和历史验收证据均不列为本次冗余项。

## 模块组织依据

[LangGraph libs](https://github.com/langchain-ai/langgraph/tree/main/libs) 将图、检查点及不同检查点存储实现分开；[DeepSeek Harness architecture](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/architecture.md) 描述可独立替换的服务边界。此次保留现有 Python／LangGraph 技术栈，采用 Web 适配、KARail 应用编排、领域阶段、通用治理与存储分开的组织方式。源码入口见 [Web 模块](../web/README.md)、[harness 模块](../harness/README.md) 和 [资产职责](ARCHITECTURE_AND_ASSETS.md)。

## 本轮验证

| 验证 | 结果与证据 |
|---|---|
| 修改前 harness | 166 项通过，100.830 秒；[日志](validation/cleanup_baseline_20261105.log) |
| 定向产品／历史测试 | 10 项通过；[日志](validation/cleanup_targeted_20261105_run2.log) |
| 修改后 harness | 167 项通过，109.453 秒；[日志](validation/cleanup_harness_20261105.log) |
| 求解器回归 | 16 项通过，187 次记录调用；[结果](validation/cleanup_solver_20261105/tests.json) |
| 实际 HTTP | 16 项通过，覆盖七个存活入口／资源和九个退役接口；[结果](validation/cleanup_web_http_20261105.json) |
| 前端组件 | 五个现有组件测试及主脚本语法检查通过；覆盖依据、记忆、会话观测、滚动确认和任务／人工命令展示 |
| 模块盘点 | 239 个 Python 模块、925 条本地导入边；未发现完全相同的非空 Python 文件或重复 JS 全局函数；[盘点](architecture/module_inventory.json) |
| 运行资产 | 严格检查通过，必需根缺失与历史运行根均为空；静态盘点和存在性检查不代替运行测试 |
| 真实模型与完整调度 | 13/13 项通过，4 次实际生成，347.632 秒；完整阶段、SSE 返回后的后台执行、人工确认、台账与原生检查点完成，旧总循环调用 0；[结果](validation/cleanup_product_live_20261105/summary.json) |
| 真实状态恢复与 JSON 查询 | 15/15 项通过，2 次实际生成，213.778 秒；真实保存候选、后续扰动版本、重复确认、归档／恢复基准、JSON 工具查询、归属和升级后备份；[结果](validation/cleanup_restore_json_live_20261105/summary.json) |

两组真实验证合计 6 次实际模型生成。恢复测试复用真实备份中的有效 L1／L2 产物并再次执行后续 FCFS；查询通过实际模型、工具和 HTTP 完成。两组验证分别保存原始记录，均未提交到产品有效图。

定向检查曾发现清理脚本留下一个比较器变量残行，导致 Web 导入失败；已删除并通过实际产品装配测试。新增子进程断言同时暴露 Windows 默认 GBK 与子进程 UTF-8 输出不一致，子进程与捕获均改为显式 UTF-8；不依赖父进程编码设置的 10 项定向复验通过，见 [日志](validation/cleanup_targeted_utf8_20261105.log)。首次失败记录保留，不计入通过结果。

部署时需重启现有 Web 服务，使进程采用新的路由注册；不终止用户正在运行的进程。本轮真实验证均使用新建隔离状态目录。

Portfolio 仍按 C45 保持未验收；本轮不重新计算 540 个场景。当前客户端归属仍为本机 cookie 隔离，企业账号／岗位权限、跨日运行和基准准入不在此次旧入口清理验收范围内。
