# KARail Harness 本机版收尾验收

2026-11-09。**本机版 Harness 主线通过本轮验收。** 当前源码覆盖真实聊天调度、滚动调度、人工接管、检查点恢复和有效图提交。共核对 292 份源码、配置与测试文件的指纹。实际浏览器发现的两处交互竞争均已复现、修正并复测。结果适用于当前项目数据、约束和隔离本机环境。[验收汇总](validation/final_acceptance_20261109/summary.json) · [最终源码指纹](validation/final_acceptance_20261109/baseline_final.json)

## 验收对象与判定

验收对象是当前源码与有效配置组成的本机浏览器产品。聊天和滚动操作经共享 `DispatchService` 进入持久任务台账，Heavy、滚动和人工核验由各自的 LangGraph 图执行，共用一个有效运行图工作区。以已确认的 [Harness 设计决策](HARNESS_DESIGN_DECISIONS.md) 为准。

- 所有写操作使用独立任务库、会话库、检查点库及工作区。启动真实 loopback HTTP、真实浏览器、实际模型、求解器与程序校验。可控故障只替换指定依赖边界，原始日志和运行数据分别留存。
- 发布阻断项包括未授权读取或提交、绕过校验或人工确认、运行图版本污染、同一工作区并行生效、显式恢复丢失或重放有效阶段、故障后静默提交、备份恢复丢失候选，以及本机用户无法通过界面完成主链。
- 用任务及执行身份、版本、候选摘要、程序校验、事件记录和有效图读回判定。HTTP 成功、按钮可点击、生成文本自称成功及单个测试计数均不足以单独判定通过。结果区分实际运行、实际运行中的受控故障、回归夹具和历史证据。
- 事故持续时间预测、Portfolio 重新验收、现场发布、企业权限以及内网部署沿用既定边界。服务日隔离用受控时钟核对。快照的冻结约束使用已验证的参考时刻，原始计划图差异另行核对。

## 测试设计

| 编号 | 用户操作或故障 | 执行与核对方法 | 判定依据 |
|---|---|---|---|
| A01 | 冷启动与统一入口 | 真实 loopback 访问首页、静态资源、会话、任务、滚动入口。扫描导入方向及有效运行资产。请求退役执行路由。 | 运行资产存在，退役入口 404。Heavy 不进入旧总循环，聊天与滚动均登记在共享服务。 |
| A02 | 聊天触发 Heavy 与断开连接 | 通过实际聊天 SSE 建任务；返回任务 ID 后关闭请求，另开浏览器或 HTTP 客户端查看。用当前模型、快照与求解得到候选。 | 后台继续至候选或明确人工状态。L1/快照/L2/L3/L4 的事件、检查点与同一任务对应；等待确认时有效图不变。 |
| A03 | 多会话与同图队列 | 一个任务等待人工时，以另一会话提交扰动并执行真实 Light。冷启动恢复队列；并发重复命令、错修订号与显式终止用回归和实际 HTTP 核对。 | 新任务排队，Light 能返回。未核对的旧队首不被跳过；后续调度绑定前一次确认版本。明确停止才释放执行位。 |
| A04 | 运行中纠正 | 在实际模型生成期间提交纠正，记录原文、旧运行退出、修订号及新运行的阶段状态。 | 已纠正字段生效，其他事故事实保留；旧执行产物不能成为新版本候选。 |
| A05 | 业务失败与恢复异常 | 首次 L3 工厂不可用时让 L3 返回结构化失败，随后恢复真实求解器。另测运行依赖抛异常。 | 结构化失败经 L4 回到 L2 并生成新规划；异常从实际检查点续接，保留有效上游。两类路径的记录可区分。 |
| A06 | 人工接管到提交 | 浏览器提交事故，受控耗尽自动尝试。先提交违反约束的完整时刻表，再提交同快照实际 FCFS 参考表。浏览器独立确认并刷新回看。 | 无效表拒绝且当前图不变。有效表须经程序约束及 PolicyEngine 通过，候选仍等待确认。确认后的有效图等于输入表，同一任务有人工来源与回执。 |
| A07 | 全节点冷进程恢复 | 在 L1、snapshot、L2、L3、L4、人工等待、提交和图回执相关边界执行真实进程退出。重启查看恢复摘要，显式继续或补回执。 | 保持任务、输入、执行、工作区身份。核对下一节点和保留产物，无越序任务、无重复提交或重复记忆。 |
| A08 | 滚动、历史与基准恢复 | 连续提交真实扰动，查阅运行图和时刻表，刷新历史。检查竞争请求、恢复基准和历史候选。 | 调度绑定上一确认版本；基准恢复为新版本，历史可读，查看历史不改变当前有效图。 |
| A08b | 服务日切换 | 仅控制服务日期，保持同一服务进程，两个服务日各执行一项真实 FCFS 并确认，再冷启动读回。 | 两天首个任务各自绑定当日基准；同库保留两个有效版本，后一天的提交不改变前一天，旧任务候选仍可读。 |
| A09 | 全部求解器的快照契约 | 八个已注册求解器各跑三目标。用独立 TTR 验证共同约束指纹、冻结事件、目标求解器实际返回。另测显式全量快照回退。 | 每个目标求解器自己给出有效结果，冻结事件差异为零。全量回退显式标记范围，股道以当前运行数据为准。 |
| A10 | 工具执行与权限 | 实际 L2、Light 与 MCP stdio；请求参数错误、未开放工具和跨 owner 读写。检查开始/结束配对及实际运行关联。 | Schema 与结果检查生效；未知或越权调用无业务副作用。MCP 为服务级观测，任务与会话事件隔离，Oracle 不进入产品规划。 |
| A11 | 临时、会话、长期记忆 | 在多会话间切换，真实确认前后比较记忆条目；使用实际嵌入和混合检索进入 L2，再查原始上下文及另一 owner。 | 当前事实优先。仅确认任务归档且幂等，明确检索来源，长期经验不覆盖新事故事实或程序结果。 |
| A12 | 模型集成与输出治理 | 核对真实生成、tokenizer 边界、模型调用关联、L4 数字/结论与程序事实；注入错误摘要检查拒绝和程序化回退。 | 当前事实不被裁掉，生成观察与任务/会话来源一致。生成说明无法覆盖校验或授予发布资格。 |
| A13 | 备份、损坏与格式回退 | 活动期间尝试备份。核对协调备份、原生线程、引用校验；在隔离副本注入缺失、损坏及未知版本。开关两态实际 HTTP，并从混合备份生成内联恢复副本。 | 活动写入有明确保护；损坏拒绝；原库不变。原生 saver 可续接内联副本，候选与有效图版本一致。 |
| A14 | 前端交互与只读证据 | 真实浏览器操作聊天、滚动工作台、恢复、人工方案、候选确认、刷新历史和图表。运行现有前端组件、JS 语法检查及 HTTP 安全边界。 | 状态与后端读回一致，控制按钮符合状态，任务及观测不会串到其他会话。浏览器错误与不可用静态依赖分别记录。 |

验收先固定源码指纹与脚本。失败按产品、测试断言或环境依赖分类，保留首次证据。产品问题修复前复现，修复后执行定向及受影响主链复测。

## 五个 Harness 模块的专项覆盖

| 模块 | 关键边界 | 检查点与应读证据 |
|---|---|---|
| 运行时引擎 | `DispatchService` 管理任务准入和后台执行，TaskStore 管理租约，工作区锁区分活进程与孤立任务，命令有独立台账 | A01–A04、A06–A08。核对排队顺序、工作区版本、停止信号、任务及命令修订号。跨进程退出后验证锁可重新获取，恢复先返回摘要。确认事务与原生图回执分开核对。 |
| 工具层 | `ToolRuntime` 负责能力检查、调用观测及契约。MCP 是独立协议入口，读取当前有效图 | A10、A11。核对 Schema、开始和结束事件配对、执行 ID、轮次和数据版本。验证七个 stdio 工具、未开放求解工具、非法参数、读不到未确认候选、确认与重置的版本传播。 |
| 记忆子系统 | 临时状态绑定执行身份，短期上下文归属会话，长期经验来自确认事务 | A03、A07、A11、A13。核对旧轮移除不裁当前事实、同任务纠正不复用旧候选、隔离 owner、实际向量和关键词召回、降级可见、每次确认恰好一份经验、备份后内容一致。 |
| 模型集成与输出治理 | L1 提取事故卡，L2 按当前图及来源规划，L4 程序事实约束摘要；准入由约束和 PolicyEngine 决定 | A02、A04–A06、A09、A12。记录实际生成次数、完成或停止、输出 token、错误回退。用篡改数字、缺列车、违反冻结约束和越权措辞检验准入；代码审查核对前端无推理或裁决分支。 |
| 编排引擎 | LangGraph 管理 Heavy、滚动和人工核验图，按 `run_id` 加载原生检查点；存储读者支持混合格式 | A02、A05–A09、A13。检查节点顺序和实际 L3 失败回 L2，确认等待的原生中断，八个退出边界，保留有效阶段，确认回执可单独补记，格式回退不重放快照。 |

本机安全边界随 A03、A06、A10、A14 验收。采用两个独立浏览器身份、伪造 Host／Origin、错修订号、错误摘要、重复确认和显式停止。记录拒绝前后的有效图和任务台账。可用性随真实工作台检查，包含冷加载、刷新、可见诊断、长模板编辑、图表和历史；服务重启由冷进程恢复检查覆盖。

## 执行与复现

在产品根目录使用 `lh` 的 Python、Node 和现有 Edge。以下 `$Evidence` 必须是独立验收目录。涉及真实进程和 loopback 的命令需要 Windows 运行环境允许本机连接。按验证器帮助给 `--output` 指定新的隔离文件或子目录。

```powershell
python -X utf8 -B -m unittest discover -s tests -t . -v
node --test (Get-ChildItem tests/harness/*_test.cjs).FullName
Get-ChildItem web/static -Recurse -Filter '*.js' | ForEach-Object { node --check $_.FullName }
python -X utf8 -B -m scripts.audit_architecture --strict --output "$Evidence/architecture.json"
python -X utf8 -B -m scripts.audit_runtime_assets --strict --output "$Evidence/assets.json"
```

| 验收批次 | 可复跑命令入口或验证器 | 隔离及证据口径 |
|---|---|---|
| Web、滚动、人工和有效图 | `scripts.validate_web_http`、`scripts.validate_rolling_background_live`、`scripts.validate_manual_http_live`、`scripts.validate_workspace_http` | `validate_web_http` 同时传 `--state-dir`。滚动分别传 `--no-rolling-stage-references` 与 `--rolling-stage-references`，验证器覆盖隔离进程的实际配置，并检查真实 SQLite 标签行。 |
| 原生 Heavy、回流和记忆 | `scripts.validate_memory_live --state-and-entry --controlled-l3-outage` | 只在第一次 L3 调用中受控禁用求解器获取，保留实际模型、后续求解、混合检索及确认。记录每一轮与任务级工具台账的对应关系。 |
| 实际纠正、进程恢复 | `scripts.validate_running_correction_live`、`scripts.validate_crash_matrix_live` | 纠正登记发生在实际 L2 生成窗口；冷进程矩阵通过指定退出码证明确实退出，应用层读取先核对真实下一节点。GPU 批次串行。 |
| 求解、摘要和回退 | `scripts.validate_snapshot_solvers`、`scripts.validate_l4_governance_live`、`scripts.validate_rolling_reference_pilot` | 矩阵的 `--input-state` 使用已留档的真实 L1 与 canonical request，各进程使用同一源；按相同约束指纹合并，实际求解仍重跑。摘要负例为明确构造，实际生成看 Heavy 记录。 |
| 可选 MCP | `tests.mcp.test_retrieval_tools`、`scripts.validate_mcp_live --state-dir …`、`scripts.validate_workspace_queries_live` | 使用既有、继承 `lh` 的 MCP 环境。版本查询脚本通过产品 stdio CLI 指定独立状态目录。 |
| 浏览器 | `scripts.validate_automatic_takeover_live`、`scripts.validate_shared_workbench_live` | 各自启动真实隔离 HTTP 服务，再执行证据目录内的 `drive_takeover_browser.py` 或 `drive_rolling_browser.py`。`probe_browser_boot.py` 单独复现延迟加载。浏览器从可见按钮发起所有任务变更。 |
| 服务日与历史兼容 | `validate_service_day.py`、`scripts.validate_task_checkpoint_http` | 前者以产品目录为 `PYTHONPATH`，仅控制日期，实际提交两份 FCFS 结果。后者通过 `--task-directory` 读取隔离的归档 v4 副本，检查只读状态和身份。 |
| 独立提交审计 | `audit_persisted_state.py` | 只读打开已完成验收数据库，核对 SQLite 完整性、版本链、任务／运行／父版本、一次提交／一次归档以及回执。 |

控制故障用来验证系统在明确失败边界的行为。人工核验的完整合法方案由同一事故卡和快照上的实际 FCFS 生成，仍需浏览器操作、程序校验与独立确认。本轮的测试输入不构成调度员现场作业验收。

## 实际发现与整改

1. **页面启动期间存在交互竞争。** 初次滚动浏览器复测在提交成功后刷新，点击导航时出现 `showTab is not defined`。在实际 Edge 中延迟主脚本后单独复现。工作台和导航等待主交互脚本就绪后开放。相同延迟下按钮受保护，脚本加载后导航正常，滚动闭环再次完成。[首次复现](validation/final_acceptance_20261109/browser_boot_before.json) · [修复复测](validation/final_acceptance_20261109/browser_boot_after.json)
2. **人工核验受理后的页面按钮与后台命令状态存在时间差。** 首个方案返回 202 后，重复提交收到 409，后端保护有效。页面现立即收起冲突操作并保留显式终止，收到旧轮询结果也不会提前开放。原测试的异步等待也改为按实际命令 ID 读取终态。同一真实 Heavy 任务从协调备份副本接续，前一浏览器已退出，因此续测服务在独立回环环境给该任务绑定测试专用替代 Cookie。浏览器重测无效拒绝、有效候选、单独确认和历史查看，未重放原自动图或生成。[原浏览器记录](validation/final_acceptance_20261109/native_browser_takeover/browser_driver_failure.json) · [同任务续测](validation/final_acceptance_20261109/takeover_continued_final/summary.json)
3. **跨进程 MCP 版本验证脚本的启动参数过时。** 首次脚本把状态目录作为位置参数交给 MCP，服务拒绝启动。改用产品现有 `--state-dir`，在确认前、确认后及重置后三次查询同一工作区，22 项通过。MCP 产品实现未修改。[复验](validation/final_acceptance_20261109/workspace_queries_final/summary.json)
4. **历史冻结差异口径已核对。** 对当前求解矩阵输入独立逐项比较，涉及 552 个车次–车站节点，包含 545 个到达时刻和 552 个出发时刻差异。24 个组合对共同参考的 2,922 个冻结到发时刻均保持一致。原计划到参考的差异单列，不能归因于事故本身。[参考差异](validation/final_acceptance_20261109/baseline_boundary_differences.json) · [实际求解矩阵](validation/final_acceptance_20261109/solver_matrix.json)

环境与观察器的首次失败保留在原日志。沙箱内 loopback 被 Windows 拒绝后改用本机隔离进程，滚动浏览器模板改用键盘追加换行，阶段标签按页面实际文本校验。首次开关两态启动没有改变产品实际配置，两个库均为内联。验证器改用隔离配置的显式参数并读回标签，首次结果只作为内联历史，不计入两态验收。基础 `lh` 跳过可选 MCP 模块，另在已有 MCP 环境运行该模块及 stdio，不计为基础回归通过项。

## 结果与证据

| 验收范围 | 本轮结果 | 直接证据 |
|---|---|---|
| 架构、资产和入口 | 271 个 Python 模块、1,105 条本地导入边，审计未发现层级反向依赖。26 个有效资产根通过存在性检查。Web 16 项通过，含 9 个退役路由返回 404。 | [架构](validation/final_acceptance_20261109/architecture.json) · [资产](validation/final_acceptance_20261109/assets.json) · [Web](validation/final_acceptance_20261109/release_web.json) |
| 基础回归 | 基础 `lh` 发现 259 项，258 项通过、1 个可选 MCP 模块跳过。既有可选环境另跑 8 项。5 组前端组件及 7 个 JS 文件的语法检查通过。 | [Python](validation/final_acceptance_20261109/release_core.log) · [可选回归](validation/final_acceptance_20261109/native_mcp_unit.log) · [前端](validation/final_acceptance_20261109/frontend_final.log) |
| 运行时、共享图与人工提交 | 滚动内联和引用模式各 58 项实际 HTTP 检查。人工 HTTP 20 项、有效图 HTTP 21 项、服务日 5 项。独立只读审计覆盖 10 个测试库中的 15 个确认版本，版本链、任务和运行身份、回执及一次归档一致。 | [内联](validation/final_acceptance_20261109/http_inline_verified/summary.json) · [引用](validation/final_acceptance_20261109/http_references_verified/summary.json) · [人工 HTTP](validation/final_acceptance_20261109/native_manual_http/summary.json) · [服务日](validation/final_acceptance_20261109/service_day/summary.json) · [数据库审计](validation/final_acceptance_20261109/persisted_readback_final.json) |
| 原生 Heavy、Light 和记忆 | 45 项真实主链检查。首轮 L3 结构化失败经 L4 回 L2，第二轮候选由程序准入。短期会话、当前图和确认经验各有来源，另一会话完成 Light 查询。运行中纠正 10 项通过，另独立读回 9 项。 | [主链](validation/final_acceptance_20261109/memory/summary.json) · [纠正](validation/final_acceptance_20261109/running_correction/summary.json) · [事故事实读回](validation/final_acceptance_20261109/correction_readback.json) |
| 工具、模型和约束 | 七个 MCP 工具的 stdio 17 项、有效图跨进程读回 22 项。八个实际求解器各跑三目标，24 个组合的独立 TTR 校验和冻结时刻核对通过。L4 负例 16 项通过。全轮记录 20 次真实生成，含一次被纠正后提前结束的旧生成。 | [MCP](validation/final_acceptance_20261109/native_mcp/summary.json) · [版本读回](validation/final_acceptance_20261109/workspace_queries_final/summary.json) · [求解](validation/final_acceptance_20261109/solver_matrix.json) · [L4](validation/final_acceptance_20261109/native_l4_governance/summary.json) |
| 编排、故障恢复与存储 | 八处实际 Heavy 进程退出，25 项矩阵检查通过。独立数据库读回显示 L1、快照、L2、L3、L4 各完成一次，一次确认和归档，后续排队任务未被接领。滚动内联回退 16 项、历史 v4 只读 5 项通过。 | [退出矩阵](validation/final_acceptance_20261109/crash_matrix/summary.json) · [阶段读回](validation/final_acceptance_20261109/crash_readback.json) · [内联恢复](validation/final_acceptance_20261109/native_inline_restore/summary.json) · [v4](validation/final_acceptance_20261109/legacy_v4_http.json) |
| 用户工作台 | 滚动链 14 项后端、11 项 Edge 检查。同一 Heavy 从首次真实自动失败的备份副本继续，人工接管 9 项后端、17 项 Edge 检查，含冲突操作收起、拒绝、独立确认、刷新和运行图查看。 | [滚动浏览器](validation/final_acceptance_20261109/rolling_browser_final_source/browser_receipt.json) · [接管浏览器](validation/final_acceptance_20261109/takeover_continued_final/browser_receipt.json) · [修复后启动](validation/final_acceptance_20261109/browser_boot_final.json) |

在同一滚动 HTTP 用例中，内联检查点库为 45.57 MiB，引用试点库为 9.91 MiB。两态分别读回 0 和 38 条引用标签。该数值衡量落盘的 SQLite 主文件，引用写入仍按现有配置默认关闭。[存储与结果汇总](validation/final_acceptance_20261109/summary.json)

## 验收边界

- **交互延迟。** 在本轮真实纠正样本中，提交纠正到旧生成退出经过 80.28 秒，旧生成产出 1 个 token，随后新输入版本继续。功能契约通过，当前交互仍须等待底层调用返回。该测量为单个样本。[纠正读回](validation/final_acceptance_20261109/correction_readback.json)
- **业务适用范围。** 当前工作区使用项目配置基准与项目约束。现场基准准入、线路安全规程及实际调度员作业仍待确认。服务日用受控日期验证分区、提交和历史读取，跨午夜列车时刻与现场运营连续性待专项验收。[边界差异](validation/final_acceptance_20261109/baseline_boundary_differences.json) · [服务日](validation/final_acceptance_20261109/service_day/summary.json)
- **功能和部署边界。** Portfolio 资格复核、事故持续时间预测、内网和企业授权、长时运行及容量指标仍按既定范围单列。内联恢复验证覆盖当前应用和原生 SQLite saver。历史应用整体兼容性待按版本核对。[设计决策](HARNESS_DESIGN_DECISIONS.md) · [内联恢复](validation/final_acceptance_20261109/native_inline_restore/summary.json)

全部提交和复测使用隔离状态，原运行配置和在用数据库保持原位。
