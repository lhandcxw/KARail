# KARail 状态维护与入口治理

2026-11-06 后续更新：任务库现为 v3，会话库仍 v2；恢复／人工核验接入持久后台命令，活动命令须结束或核对中断后备份。本文保留 v2 阶段的历史实现与验证，当前接口见 [后台人工命令](HARNESS_BACKGROUND_COMMANDS.md)。

更新：2026-11-05。本文件记录状态治理与当时 C46 调试登记阶段；后续用户以 C47 取代旧调试交互保留要求，执行入口和写入钩子已退役，历史操作只读保留。当前入口以 [入口退役记录](HARNESS_ENTRY_RETIREMENT_20261105.md) 为准。C45 的 Portfolio 未验收状态保持不变。下文调试调用与测试数为该历史阶段记录。

## 接入结果

| 职责 | 实际实现 | 边界 |
|---|---|---|
| 状态升级 | `harness/schema.py`、`schema_definitions.py` 集中产品 DDL，任务库 v2／会话库 v2，事务内增量升级、升级前单库快照、角色和列定义核对 | 不自动降级；未知未来版本和列漂移拒绝继续。LangGraph 自己的检查点结构仍由其 SQLite saver 管理 |
| 协调备份 | `harness/state_backup.py` 锁定任务写入、取得各工作区 OS 锁，再锁定其余状态库写入，使用 SQLite backup API 生成独立快照 | 活动 Heavy、人工核验或未结束会话／调试请求时拒绝；维护期间需要写库的请求可能等待或失败 |
| 恢复 | 校验清单、成员角色／版本／SHA256、SQLite 完整性／外键和任务引用的检查点；只恢复到新目录 | 不覆盖正在使用的库，不自动修改产品配置或继续执行。孤立运行仍须检查后显式恢复 |
| 会话观测 | JSON 与 SSE 请求的路由、Light 本地模型／工具事件写入会话库；任务域事件另存任务库 | 两者用原始调用 ID 区分；预热、嵌入与远程模型不计入本轮本地生成台账 |
| 独立调试观测 | 七类执行入口登记 owner、原始请求 SHA256、状态、响应 SHA256、会话引用及模型／工具事件 | 保留原交互；独立调试操作不是可恢复后台调度任务，completed 不表示调度方案准入或提交 |
| 上下文容量 | 当前部署 tokenizer 计数，预留实际 max_new_tokens；应用窗口与可读取模型原生窗口取较小值 | 只有调用方明确标注的历史前缀可按完整轮次移除；默认保护全部消息，当前事实超限时拒绝该次生成 |
| 平均指标展示 | L4 区分“L3 上游平均指标”与“固定列车集合平均最大出发延误”，保留原始数据 | 当前比较器的 MIN_AVG_DELAY 排名使用 fixed_population_avg_max_delay_seconds；兼容平均字段不得混用，不修改研究统计定义 |

任务、会话及扩展表不再由多个构造函数分别创建。迁移前快照位于原数据库旁，名称为 `原文件名.pre-v2-唯一标识.sqlite3`。它是单库升级回退材料，不代替多库协调备份。升级在新服务读取旧库时发生；部署本轮代码需要重启旧进程。

## 备份与恢复命令

适用 Windows PowerShell、lh 环境；工作目录 `D:/my-project/railway_dispatch`。以下使用默认配置路径，实际部署应与有效配置一致，目标目录须尚不存在。

```powershell
& 'E:/Anaconda3/envs/lh/python.exe' -B -m scripts.manage_harness_state backup `
  --state-dir data/harness --chat-db data/chat_history.sqlite3 `
  --destination data/state_backups/20261105_01

& 'E:/Anaconda3/envs/lh/python.exe' -B -m scripts.manage_harness_state verify `
  --bundle data/state_backups/20261105_01

& 'E:/Anaconda3/envs/lh/python.exe' -B -m scripts.manage_harness_state restore `
  --bundle data/state_backups/20261105_01 --destination data/state_restored/20261105_01
```

恢复回执给出 `harness_state_dir` 和 `chat_store_path`，供维护人员核对后选择；没有自动替换当前路径。目录中不复制 OS 锁文件。任务库和会话库是必需成员；Heavy／滚动／人工检查点未使用时可缺省，但已被任务产物引用的成员不可省略。

### 引用检查点的内联回退

需要使用只支持原生内联检查点的程序时，用当前维护命令从最新协调备份恢复到新目录。

```powershell
& 'E:/Anaconda3/envs/lh/python.exe' -B -m scripts.manage_harness_state restore `
  --bundle data/state_backups/latest --destination data/state_restored/inline_20261109 `
  --inline-checkpoints
```

命令验证源清单、引用目标和内容摘要，再展开目标副本的引用。成功回执中的 `inline_checkpoints` 记录转换行数及目标检查点文件 SHA-256。展开后磁盘用量可能回升。以成功回执和目标路径完成切换前核对。此选项只转换检查点存储格式，目标程序还须兼容任务库、会话库和流程版本。见[内联回退实测](validation/rolling_inline_restore_20261109/summary.json)。

清单完整标志在各成员验证后写入；没有完整清单或摘要不符的目录不能作为恢复包。备份只包含登记的 SQLite 状态，不包含模型权重、知识原文、证书或整个部署环境。原运行资产仍按 [资产说明](ARCHITECTURE_AND_ASSETS.md) 管理。

该实现使用 [SQLite backup API](https://www.sqlite.org/backup.html) 和显式写事务；SQLite 支持多个读事务、单个写事务，`BEGIN IMMEDIATE` 提前取得写事务，见 [事务文档](https://www.sqlite.org/lang_transaction.html)。多库协调、工作区检查和新目录恢复是 KARail 产品代码的职责，不是数据库接口自动提供的业务能力。

## 入口、归属和展示

- `GET /api/conversations/{id}/observations`：后端汇总该 owner 会话的实际请求模型／工具记录，后台任务单独统计。
- `GET /api/conversations/{id}/observations/events?after=0`：原始事件分页读取，包含请求 ID、来源入口和既有有界模型输出记录。
- `GET /api/operations`：最近最多 100 个已归属独立操作，支持 after 游标跟踪新记录。
- `GET /api/operations/{id}`：该操作的状态、模型／工具记录及 `resumable_dispatch_task=false`。
- 独立执行入口包括 dispatch、scheduler_comparison、workflow_start／next／continue／reset、preprocess_debug。响应头提供 `X-KARail-Operation-ID`；原逐层点击方式不改为后台自动流转。
- 前端新增会话调用与独立调试记录入口和原始证据链接；只渲染后端统计，不推断工具成功、恢复节点、token 数量或方案准入。

归属仍是本机客户端 cookie 标识，不是企业账号／岗位认证。旧分层调试会话仍按原 SessionManager 保存；进程退出后不能因有操作日志就宣称其逐层状态可以恢复。

## 上下文与统计口径

`harness.context_total_tokens=16384` 是产品应用上限，包含输入与输出预留，不是对模型最大能力的声明。本轮实际记录读取到当前模型原生窗口 262144；按两者较小值检查，其他模型仍需各自验收。

Light 在构造当前用户消息前声明历史边界；随后的工具调用、工具结果和补充提示都属于受保护部分。L1／L2／L4 等未声明历史边界的调用默认保护全部消息。格式修复追加一条 user 消息，不会使此前的当前事故事实变成可移除历史。不会生成替代性的历史摘要，也不改写用户持久原文。

该机制属于有界历史选择与容量检查；长期记忆的自动遗忘、全系统数据保留策略和语义压缩尚未接入。

## 测试证据与问题处理

- 修改前 [149 项基线](validation/state_observation_baseline_20261105.log)通过。
- [扩展真实主线首轮](validation/state_entry_mainline_20261105_run1/summary.json)：6 次实际生成，529.200 秒，40/41 项检查通过。真实模型、实际 BGE-M3／求解器、会话观测、token 记录、活动任务拒绝备份、真实图恢复、跨会话 Light、三次扰动承接及恢复基准图通过；重复确认与下一任务启动的交错返回 409，首轮 passed:false 保留。
- 该问题定位为回执读取与执行位置耦合；已确认回执现在走只读校验路径。检查点补登记未完成且位置忙时明确返回延期标记，不重复求解或提交。
- [真实保存图复验](validation/state_restore_replay_20261105_run1/summary.json)：13/13 项通过，84.696 秒；复用原实际 Heavy 检查点，重新调用第三次 FCFS 求解器，核对重复确认、归档、恢复基准和升级后备份；旧 L1 调试接口新增 1 次实际生成并记录，非法算法对比请求正确登记为失败。没有重算仍有效的 L1／L2 产物。
- [实际 tokenizer 保护边界](validation/actual_tokenizer_protected_20261105.json)通过：128-token 测试窗口中移除两条完整旧历史，保留当前消息；格式修复未解除事实保护。没有调用模型生成，不计入推理次数。
- [最终 166 项 harness 回归](validation/state_entry_protected_release_20261105.log)、[16 项求解器检查](validation/state_entry_solver_20261105.log)通过。
- [真实 Light SSE 与已保存历史](validation/state_light_protected_20261105_run1/summary.json)：6/6 项检查通过，2 次实际生成；显式历史边界、生成容量、实际只读工具事件和原始历史保留通过。初轮连续主线、保存图复验与本项共记录 9 次实际生成，未将 tokenizer 探针或确定性夹具计为模型生成。
- [隔离状态 MCP 七工具／11 项](validation/state_entry_mcp_20261105_run2/summary.json)、[七个实际 HTTP 路径](validation/state_entry_web_20261105.json)、[五个前端组件](validation/state_entry_frontend_release_20261105.log)通过；脚本语法检查通过。没有执行浏览器视觉验收。
- [实际升级后备份的 CLI 核验输出](validation/state_cli_verify_release_20261105.json)保留。运行资产检查和 `pip check` 通过；本轮没有新增第三方依赖。
- 受控取消、结构漂移、缺失成员、非法结果及竞争用例均单列为契约／故障注入测试。

测试发现并更正了：旧迁移夹具错误保留新迁移元数据、MCP 隔离参数分支漏导入、诊断脚本相对路径 URI，以及 tokenizer 探针把 BatchEncoding 当普通 dict。后者仅在探针归一化中出现；产品适配器原有 `_prepare_inputs` 已处理该返回类型。原始失败记录和状态保持可复查。

全部验证使用隔离数据库或已保存真实验收状态的副本；未覆盖或升级产品用户数据库，未修改实验材料。Portfolio 540 场景按 C45 保持未验收，不能用版本标记或本轮局部测试替代重新验收。
