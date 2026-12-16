# 产品层接口契约

2026-11-06 C50：L2 移除 query_oracle_stats，旧调用不再进入工具执行；新候选可返回 tool_evidence.observations（逐调用完整返回及实际结构化预览），历史候选该字段可缺省。预览契约、字符与 token 区别及持久化边界见[执行治理](HARNESS_EXECUTION_GOVERNANCE.md)。

本文档只描述产品代码的稳定调用面；`experiments/` 不属于本契约。参数名称以源码为准，修改接口时同步更新本文件及回归测试。

## 聊天与工具契约

`/api/agent_chat`、`/api/general_chat` 与 `/api/agent_chat_stream` 在发布调度方案前核对 `policy_decision.decision == "accept"`、`validation_result.is_valid is True` 和 `explanation_admitted is True`。任一项缺失或未通过时，JSON 返回 `success=false`，SSE 发送 `error`，会话记为失败。响应保留已有证据和准入字段，不附带方案正文或优化运行图。轻量回复、信息补全和任务登记回执沿用各自契约。

`LLMAgent.handle` 优先使用显式 `session_history`，包括空列表。省略时先取当前会话缓存，缓存缺失才读取 SessionManager。按配置截取最近消息，相同内容的不同轮次保留顺序。纠正请求用于路由的说明文字不写入本轮用户消息，已返回的调度结果与追问准入记录分别持有数据副本。

同步和流式调度结果共用 `web.dispatch_response` 计算指标，并保留各自的响应字段。SSE 消费端在队列超时且工作线程已退出后再读一次队列，优先发送已入队事件。客户端断开后的任务状态仍由相应任务接口提供。

普通 JSON 与 SSE 共用轮次提交条件。补全请求保留待补事故卡与可用车次、站名，查询请求保留未完成事件。纠正登记失败时，原轮次保持原状态。

持久会话收到 `dispatch_task` 时，SSE 在聊天轮次完成写入成功后才发布登记回执。若轮次已被其他写入方关闭，返回 `error` 并提示核对任务列表。若本地停止信号已生效，返回 `canceled`。两者都不撤销已登记的后台任务。

聊天页面通过 `POST /api/conversations/<session_id>/cancel` 提交当前 `request_id`。只有空请求体和 `{}` 表示整会话取消。非空对象缺少有效标识时返回 HTTP 400。SSE 终态包括 `result`、`error`、`canceled`。回执字段、并发和持久任务边界见[会话请求生命周期](../web/README.md#会话请求生命周期)。

`SkillRegistry.get_tools_schema()` 返回全部工具定义的独立副本。`read_only=True` 仅返回已登记的五种运行图查询工具，沿用完整列表的相对顺序。MCP 另按配置筛选并加入检索工具。外部修改返回值不改变注册表内部使用的校验规则。

## 共享任务工作台

- `GET /api/dispatch/tasks?view=workbench&session_id={id}` 返回归属任务 ID。`session_id` 可省略。默认列表及原有详情接口继续返回完整任务记录。
- `GET /api/dispatch/tasks/{id}/workbench?after=0` 返回轻量任务 `task`、增量 `events`、`next_cursor`、后台命令摘要 `commands`、可用操作 `actions` 和人工提示 `operator_notice`。跨客户端读取返回 404，无效游标返回 400，投影期间任务修订发生变化返回 409。读取命令回执沿用孤立命令核对，继续执行须显式提交。
- `actions.queue` 提供 `review` 或 `activate`，`actions.input` 提供 `correct` 或 `revise`，不可用时为 `null`。其余开关覆盖停止、恢复、人工核验、确认、回执补记和证据查看，`retry_commands` 提供可展示的命令 ID。
- 任务修订号和候选摘要是业务命令的核对依据。恢复继续使用后端摘要中的 `expected_next_stage`，冷队列继续使用当前服务的 `review_token`。操作投影供显示，后端在写入时重新校验归属、修订号及业务条件。

## 分层工作流

| 层 | 公共入口 | 输入重点 | 输出重点 |
|---|---|---|---|
| L1 数据建模 | `Layer1DataModeling.execute(user_input, canonical_request=None, enable_rag=True, previous_accident_card=None, stream_callback=None)` | 用户描述、可选 L0 请求和上一轮事故卡 | `Dict`，包含事故卡或补全问题；L1 使用独立 LoRA 时适配器不可用应抛出 `LoRAUnavailableError` |
| L2 规划 | `Layer2Planner.execute(accident_card, previous_feedback=None, network_snapshot=None, enable_rag=True)` | 事故卡、L4 反馈、网络快照 | `Dict`，包含 `planner_decision/knowledge_context`；无有效策略 JSON 时抛出 `RuntimeError` |
| L3 执行 | `Layer3Scheduler.execute(planning_intent=None, accident_card=None, trains=None, stations=None, planner_decision=None, network_snapshot=None, enable_rag=True)` | L2 决策和调度数据 | `Dict`，包含求解结果、比较信息及 `knowledge_context` |
| L4 评估 | `Layer4Evaluation.execute(skill_execution_result, solver_response, enable_rag=True, comparison_results=None)` | L3 结果和求解器响应 | `Dict`，包含评估报告、策略文本、必要的反馈及 `knowledge_context` |
| 统一 Agent | `LLMAgent.handle(user_input, session_history=None, time_budget_seconds=..., session_id=None, stream_callback=None)` | 用户输入、会话和时间预算 | `Dict`；时间预算须为有限正数且不超过 `threading.TIMEOUT_MAX`，非法值在进入工作流前失败 |

### 字段、单位与转换位置

| 边界 | 字段和类型 | 约束与转换 |
|---|---|---|
| L1→L2 | `accident_card: AccidentCard`；补全分支 `needs_more_info: bool` | 补全信息不等于工作流完成；Web 展示时再序列化模型 |
| L2→L3 | `planner_decision: dict`；`recommended_solvers: list[dict]` | 每项含 `solver`，可含 `priority/time_limit/optimality_gap/role/reasoning`；时间限制单位秒 |
| L2→L3 | `optimization_objective: str` | 允许 `min_total_delay/min_max_delay/min_avg_delay`；L3 拒绝其他值 |
| L3→L4 | `skill_execution_result: dict`、`solver_response: dict` | 前者延误字段为分钟；后者 `metrics.*_delay_seconds` 为秒；失败时两个对象均含 `success: false` |
| L4→工作流 | `evaluation_report`、`rollback_feedback`、`policy_decision` | 前两项为领域模型；策略决策以字典返回；Web 不重新实现评估规则 |
| L4→L2 | `previous_feedback: dict` | 保留失败类型、指标证据和建议；单条字符串建议规范为单项列表，数值 0 不视为缺失 |

L3 的兼容签名保留 `accident_card=None`，但执行要求 `AccidentCard` 对象；错误类型在数据加载和求解前返回失败包。L1–L4 领域对象定义在 `models/workflow_models.py`，汇总和层间转换集中在 `llm_workflow_engine.py`。修改格式应先改模型与该转换点，再调整直接消费者；不在 Web 和工具内复制转换逻辑。

L1 跨轮合并按首次出现顺序合并车次并同步数量；本轮明确提供站点或区间时，位置类型、代码、名称与区间整体取本轮值，无新位置时保留上一轮位置。工作流引擎首次创建加锁，初始化异常不缓存实例，下次调用可重试。

L1 没有提供事件时间时，仅从输入中唯一明确的完整日期和时刻补齐；支持中文年月日和 ISO 日期，非法日期、多时刻及相对时间不据此推断。已有 `start_time/fault_report_time` 优先保留。`CanonicalDispatchRequest.event_time` 传给 SnapshotBuilder，快照不读取不存在的请求时间字段；可选请求标识取 `metadata.request_id`。

L1 将 Grounding 回写合并到事故卡字典后，通过 `AccidentCard.model_validate` 校验；默认值为字符串的字段收到 null 时恢复模型默认值。该转换不重映射场景类别，不修改 `is_complete/rescheduling_ready` 准入策略。

L3 对所有求解器应用同一有效快照，包含 FCFS 基线及 hierarchical；后者通过既有 `external_snapshot=True` 跳过内部再次裁剪。无有效快照时仍沿用全量回退。L2 推荐的 `time_limit/optimality_gap` 传入求解器适配器，不代表线程强制取消。

## ReAct 与工具调用

入口维护接口现包括 `/api/conversations/{id}/observations` 及其 `/events` 分页、`/api/operations` 和 `/api/operations/{id}`。会话、任务及独立调试分别归属与统计；操作响应头含 `X-KARail-Operation-ID`。调试交互按 C46 保留，不因有操作记录而成为可恢复任务。版本化状态库、维护 CLI 与 token 历史边界见 [状态与入口契约](HARNESS_STATE_AND_ENTRY_GOVERNANCE.md)。

本机任务主线当前增加共享 `harness/tool_runtime.py`：五个 LangChain 只读工具与七个 L2 引用工具在原响应形态外，统一记录 `karail_tool_event_v2`。保留原 call_id，每次调用生成 execution_id；身份、阶段、调用主体、缓存来源、错误类别及结果 SHA256 进入 task_events。任务归属化查询为 `GET /api/dispatch/tasks/{id}/tools`，不开放额外执行能力。结果 success 须为布尔值，非有限数和不满足注册输出契约的结果不作为成功返回；取消／超时继续传播。

- 统一内部响应由 `adapters/tool_protocol.py` 规范为 `{content, tool_calls, assistant_message}`；每个调用为 `{id, name, arguments}`，`arguments` 为字典。错误 JSON、非对象参数、批次内重复 ID 拒绝进入执行。
- 历史顺序为 `assistant(tool_calls)`，随后每个调用对应 `tool(tool_call_id, content)`；工具结果文本使用 JSON 或既有观测模板。所有批次调用逐项执行，结果 ID 与调用 ID 配对。
- 本地 Qwen 模板接收字典参数；远程 API 边界由 `LLMCaller._api_tool_messages` 转为 JSON 字符串，不修改内部历史。
- L2 工具执行由 `_TOOL_BACKENDS` 分派，参数类型按 `TOOLS` 校验；缺省字段仍沿用事故卡片默认值。`agent_workflow.max_tool_rounds` 限制工具批次数，之后允许一次最终策略生成。
- Light 模式只允许 `get_train_status/query_timetable/quick_line_overview/check_impact_cascade/network_status`，执行前校验必填项、类型、枚举、额外字段和数值边界，并递归检查对象及数组项。最终总结异常、空回答或再次调用工具均不返回空成功结果。
- 此校验器是当前 schema 所用约束的子集，不是完整 JSON Schema 实现；新增约束关键词须同步扩展校验。事故卡和网络快照通过内部关键字参数传递，不属于模型工具参数。

`generate_dispatch_notice(audience?)` 通过内部上下文接收事故卡，按 YAML 模板生成需人工复核的事故信息告知草稿。只展示事件时间、类型、故障、位置、预计持续和全部已记录车次，缺失信息显示“待补充”；不调用模型，不生成扣停、限速等动作。名称和返回字段保持兼容；真正的方案通知尚未接入 L3 计划输入。

## RAG

- `RAGRetriever.retrieve(query, top_k)` 返回排序后的知识文档；`retrieve_for_layer(layer, query, accident_card, top_k)` 返回 `content/sources/documents/relevance_gate/fallback_used`，由知识路由控制层级来源。
- `rag.evidence.retrieve_context(layer, query, accident_card=None, enabled=True)` 统一提供 `layer/query/status/sources/content`。`status` 为 `disabled/no_match/retrieved/unavailable`；对外依据记录通过 `evidence_record` 去除重复的 `content`。
- 各层返回 `knowledge_context`，编排器在 `debug_trace.knowledge_contexts` 汇总；引用项含 `citation_id/category/title/source_path/content_sha256/excerpt`。逻辑定位符不等于独立文件路径，正文摘要对应检索全文。全局开关沿工作流传递。
- L1 的 `fact_evidence` 包含事实行、车次/拓扑/时刻表标志及四份结构化源文件 SHA-256；自然语言参考与事实验证分开。提取 JSON 须包含 `fault_type/scene_category`；参考元数据 JSON 不作为事故卡接受。
- `HybridSearcher.search` 返回 `score/keyword_score/vector_score/doc/source/query_type`；`source` 是知识类别，过滤和去重使用该字段。文档 ID 在类别内部识别，跨类别相同 ID 不互相覆盖。
- `HybridSearcher.search` 的 `categories=None` 表示全部类别；`retrieve_by_category` 的 `None` 默认选取策略、基础和程序三类。两者的空列表均表示无类别；`top_k=0` 返回空结果，负数、布尔值或非整数拒绝。
- `VectorStore.add` 接收 `(N, dim)` 有限向量及逐条对应的元数据列表；查询只允许 `(dim,)` 或 `(1, dim)`。加载要求索引维度、条数与元数据一致，失败保留已加载状态；返回元数据副本。
- 嵌入维度以实际模型返回值为准；同一嵌入实例初始化串行化。每个检索器持有独立混合检索对象，不重置其他知识目录的检索状态。

- `retrieve_by_category(query, categories, top_k, min_score, relevance_threshold)` 返回按类别过滤、二次门控后的文档列表。分层入口允许关键词无命中时执行语义检索，候选仍受来源和相关性门控，来源数不超过 `top_k`。
- 分层路由的 `enhanced_query` 用于召回，`relevance_query` 用于关键词、向量补充及兜底门控；后者只包含原查询及 L1/L2 具体卡片事实，不包含通用增强词。阈值保持配置值，无匹配时允许返回 `no_match`。
- 索引元数据保留与编码正文一致的 `text`；构建器逐类别校验并重建缺失或过期索引。实际接线及维护见 [RAG 文档](KNOWLEDGE_BASE_AND_HYBRID_RAG.md)。
- 通用混合检索加载要求 `manifest.json` 的嵌入身份及索引/元数据摘要匹配；包含实际模型文件、相关包版本、维度、精度、归一化及截断长度。失败时混合索引不可用，既有关键词检索保留。通用 `VectorStore.load` 未传 `expected_identity` 时保留旧格式兼容。
- `scripts/evaluate_rag.py` 接收来源级查询标注，分别统计 reviewed 与 draft；默认跳过草稿。仅计算检索来源指标，不评估生成结论真实性。
- `CaseManager(cases_dir=None, index_file=None)` 与 `CaseRetriever(cases_dir=None, index_file=None)` 使用相同路径约定：默认读取产品案例目录及索引；自定义 `cases_dir` 使用该目录同级的 `index.json`，显式 `index_file` 优先。案例 JSONL 与索引应配套维护；该接口调整不改变入库判定、效用评分或相似性计算。

## 模型路由

- 基座模型路径、量化、推理提供商和 vLLM 地址由 `config/dispatch_env.yaml` 及本机覆盖文件读取。
- L1 的 `l1_finetuned` 配置单独指定 LoRA；其他层使用基座模型。L1 LoRA 加载失败不会静默改用基座。
- 服务器部署只需切换统一配置中的推理提供商与端点；产品层接口不直接依赖 vLLM 进程实现。

## MCP stdio

可选入口为 `python -m railway_agent.adapters.mcp_server`，运行目录为 `railway_dispatch/`。独立环境安装 `requirements-mcp.txt`；已核验的 SDK 为 `mcp==2.2.0`，Python 3.10+。协议消息使用 stdout，服务日志及产品输出使用 stderr；调用串行执行。

- `mcp.name/tools` 在统一 YAML 配置。仅开放现有五个查询工具，schema 直接复用 `SkillRegistry`；Light 与 MCP 共用 `READ_ONLY_TOOL_NAMES` 能力边界，不开放调度执行、状态写入或任意工具代理。
- `retrieve_knowledge(layer, query, accident_card?, enabled?)` 返回 `{success, tool, data}`，`data` 为统一检索包；层级限定 `L1/L2/L3/L4/LIGHT`。
- `retrieve_l1_facts(user_input)` 返回 `{success, tool, data}`，`data` 为结构化事实与来源摘要。
- 查询输出保留 `DispatchSkillOutput` 字段，输出 schema 从该数据类生成；检索输出声明 `success/tool/data` 及可选 `message`。成功和失败均保持对应字段结构，同时返回文本与结构化内容。
- 执行/参数失败标记 `isError`，未知工具返回 `-32602` 协议错误；检索 `no_match/disabled` 属于正常结果，`unavailable` 标记执行错误。
- 只读资源 `railway://tools/schema` 提供当前开放工具的输入/输出 schema；`railway://knowledge/routes` 提供五层路由与上下文限制，均为 JSON。资源仅按完整 URI 白名单匹配，未知 URI 返回 `-32002`；不读取任意文件，也不暴露模型路径、密钥或完整运行配置。配置改变后重启服务器。
- schema 资源附 `contract_version/contract_sha256`。调用结果 `_meta` 附 `railway/request_id`、`railway/elapsed_ms` 及同一契约版本/摘要；耗时包含串行队列等待。业务字段与 MCP 协议版本分开管理，schema 改动可由摘要识别。
- 输出按声明的 JSON Schema 验证；使用 MCP SDK 已声明依赖 jsonschema，并拒绝非有限 JSON 数值。格式错误转换为对应类型的失败包。输入仍使用产品参数校验器所支持的约束子集。
- 成功检索包验证层级、状态及来源字段；成功事实包复用 `L1FactEvidence` 数据类生成的 schema。失败包仍允许空 `data` 并标明错误，不把缺少来源字段的对象标记为成功结果。
- MCP 是外部协议适配边界；内部 ReAct、LLM Function Calling 和层间领域对象继续沿用原有接口。尚未实现 MCP HTTP、提示接口或产品侧远程 MCP 客户端；本机 SDK 客户端用于验证。

SDK 与协议依据：[官方 Python SDK](https://github.com/modelcontextprotocol/python-sdk)、[工具协议](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)、[资源协议](https://modelcontextprotocol.io/specification/2025-11-25/server/resources)。

## Web 边界

- 默认同源；`app.cors_origins` 为空时不注册跨域中间件，跨域场景必须显式配置来源白名单。
- 上传请求受 `app.upload_max_bytes` 限制，超限返回 HTTP 413。
- 异常响应默认使用稳定公共文案；`app.expose_error_details` 仅在明确需要诊断时启用，生产默认关闭。
- SSE 后台异常同样使用公共文案；详细异常只写入服务日志。请求体超过 `MAX_CONTENT_LENGTH` 时返回 JSON 413。
- 滚动时域 dispatch 的 `delay_minutes` 必须为非负整数，`time` 必须为 `HH:MM` 或 `HH:MM:SS` 且在合法时钟范围内；请求体必须为 JSON 对象。
- `/api/` POST 在业务执行前检查 JSON 对象和公共字段类型；语音上传保留 multipart，滚动 reset/save 保留空请求体兼容。
- workflow 的 `original_input` 保存累计补充输入；失败、待补全和已完成分别返回对应状态，待补全不标记 `is_complete`。会话读取返回副本，更新通过管理器方法。
- Agent 对话、通用对话、比较、工作流开始/继续/补全及 SSE 转发已产生的 `knowledge_context/knowledge_contexts/fact_evidence/tool_results`；没有产生的记录不重新检索或补写。兼容 `AgentResult` 的这些可选字段默认 `None`。工作流异常、超时和终端拒绝保留此前已取得的知识与事实记录。
- 滚动时域共享状态路由用同一锁串行处理；`solver` 校验注册表后写入实际求解器，未知事件类型、非整数延误和早于冻结边界的事件被拒绝。
- 滚动 dispatch 在求解前检查列车和其经停站；未知查询不返回成功。求解失败保留上一有效运行图及延误指标，失败订单的优化后延误为 `null`。
- 滚动时域保存调用 `DiagramStore.save(rhs, state, date_str="")`，路由不得直接传入重构后的时刻表。

## 延误指标与排序

公开调度应答的 `dispatch_metrics` 和 `delay_statistics` 保留 L4 的 `avg_delay_minutes`，并传递 L4 元数据中的 `fixed_population_avg_max_delay_minutes`。缺失时为 `null`。两者分母及用途见[延误指标适用范围](ARCHITECTURE_AND_ASSETS.md#延误指标适用范围)。单求解器包装接口收到缺失目标字段的成功记录时返回失败及字段名。比较工具将此类结果标为失败，不以零值排名。

当 L4 的 `quality_reference.status` 为 `checked` 时，新记录的 `frozen_departure_count` 表示约束中冻结出发时刻的车次与车站组合数。旧记录缺失该字段时数量未知。`additional_max_delay_minutes` 是候选与参照在每个节点的出发时刻正差的最大值，不能用两个方案的最大延误相减代替。

L4 在 `evaluation_report.metadata.quality_reference.total_delay_breakdown` 返回固定顺序累计延误分解。仅 `status=checked` 时读取数值，单位为秒。旧记录缺失或 `status=unavailable` 时不得补零。

| 字段 | 含义 |
|---|---|
| `base_seconds` | 保留冻结时刻和计划时长下限，移除显式注入后的累计出发延误 |
| `propagated_seconds` | 在相同边界及计划时长下限下恢复显式注入的累计出发延误 |
| `injection_increment_seconds` | 注入后基线减基础累计 |
| `candidate_seconds` | 候选相对计划时刻的累计出发延误 |
| `improvement_seconds` | 注入后基线减候选累计，负值表示候选增加延误 |

## L2→L3 推荐边界

- `planner_decision.recommended_solvers` 必须是列表；每项必须含已注册的 `solver` 字符串。
- L3 会规范化大小写、过滤未知名称并去重；没有有效推荐时使用 FCFS 安全基线。
- L3 不接受 Web 侧直接构造的未知调度器名称；可用名称以 `SchedulerRegistry.list_available()` 为准。

## 兼容性规则

1. 新增字段应保持旧字段语义，删除字段前先更新调用方和回归测试。
2. 层间对象优先使用 `models/` 中的数据模型；不得在 Web 路由内复制调度领域对象。
3. 错误响应必须保留 `success: false`；模型层的结构错误不得转换为静默基座回退。

`DispatchEnvConfig.get/get_constraints/get_station_defaults` 返回独立容器副本；调用方修改返回值不改动进程配置。本机覆盖合并完成后才发布缓存，修改 YAML 后仍需重启进程。

## 部署与验证边界

- 线程池 `as_completed` 返回已完成任务，`future.result(timeout=...)` 不能控制之前的执行时间；L3 已删除这一无效参数，运行时限传给具体求解器。当前线程执行方式不提供原生求解器的强制终止，硬时限需要单独设计进程隔离。
- Web 尚未实现应用级身份认证和会话归属校验；受控内网不等于具备这些能力。滚动时域当前是共享运行图，不是每用户独立运行图。
- 当前验收范围为本机访问；用户已确认本轮保持该范围。多人内网开放须另行处理身份与会话归属。
- 远程 vLLM 和云端语音未在本轮离线环境实测。模型查询样例与桩测试分别记录，不据此声明完整调度准确率或不存在未知漏洞。
- 【未经验证】此前 G651 查询样例的自由文本总结附加了工具结果未提供的法规/安全间隔，并出现停站计数偏差，基于模型行为观测总结。本轮已加入参考来源和证据提示；尚无完整语义评测证明这些偏差已消失。
- L1 `is_complete=true/rescheduling_ready=false` 时，编排器仍按既有 `is_complete` 准入。用户明确要求保留现有逻辑，此处记录字段含义与准入行为不完全一致。
- 【未经验证】实测 L1 输出包含当前三类场景之外的“动车组故障”，基于模型行为观测总结。此次保留已有分类兼容行为，未自动重映射场景；事件时间中的时区语义仍须单独规范。


## 2026-10-06 L4准入与缺失值

本机任务分流与流程详见[工作流](LLM_AGENT_WORKFLOW.md)。L4返回`validation_result`、`policy_decision`、`explanation_admitted`、`explanation_validation`。未准入的`natural_language_plan`为空，不调用解释模型；解释检查失败时返回程序事实说明，其`llm_response_type=grounded_fallback`，不会改写Policy。

`EvaluationReport.total_delay_minutes/max_delay_minutes/avg_delay_minutes/affected_trains_count/solving_time_seconds/on_time_rate/punctuality_strict`允许null。消费方须显式区分缺失和真实零；评级unknown表示没有可用评级。`feasibility_score`在当前L4路径是程序兼容标志0/1，`metadata.feasibility_score_source`标记其来源，不是模型预测概率。

只有硬约束通过且PolicyEngine=accept的结果可构建成功工作流；终端FCFS未准入返回success=False及拒绝原因。其他候选“求解成功”不自动等同于独立验证通过。


## 2026-10-07 接口收口

更新说明：此前“保留未知L1分类兼容行为”的段落是历史状态。用户随后授权直接处理验收问题；当前仅在用户文本明确出现封锁、限速或故障时规范化对应场景，未知类别不默认映射为临时限速。L1权重及系统提示未变，程序卡片规范化和事实证据门控已变；`is_complete=true`也必须通过列车、拓扑、运行图证据门控。

L2在模型规划前由程序执行Portfolio 必需查询，结果记录为`planner_tool_evidence.actor=program_prequery`。同轮重复查询复用该轮返回副本，新轮重新查询。此记录不能描述为模型自主调用工具。FCFS基线首位、禁用非基线求解器和L4准入规则继续有效。

案例写入要求实际L4验证通过、Policy准入及有限有效指标；选中求解器取实际L3结果。新案例写入完成后才替换旧案例索引，写入失败保留旧记录。合成验收使用正式库副本，正式历史案例不作为可删除的测试夹具。

查询响应与SSE同时转发`query_type/raw_data/content`；没有成功查询工具数据时不返回成功查询。多轮工作流入口仅接受调度/补充状态，完整结果转发准入、验证及自然语言方案；知识问答与查询使用主助手。

运行图按车站编码对应原始/调整时刻，返回`changed_trains/original_trains_drawn/optimized_trains_drawn`。原图与优化窗口列车规模分别展示，不将窗口图宣称为全线调整图。图像请求超时保留已完成方案并提供重试。

滚动时域统计正延误记录，空运行图记录不计为延误列车。前端保留0分钟输入，拒绝负数/小数和非法时钟，计算期间阻止重复事件提交。滚动时域求解结果与L1–L4的Policy准入范围分别记录。

`LLMAgent.analyze_with_comparison`通过统一handle→L1-L4比较，不再执行第二个比较器替换已获准入的结果。`balanced`保留工作流目标；`min_total_delay/min_max_delay/min_avg_delay`经独立校验参数传入L3及终局选择，原始用户文本不改写。未知准则拒绝。通用`handle`和工作流可接收可选`optimization_objective`，只允许上述三种目标。

明确追问此前方案时，复用会话中的已准入且通过检查的说明，或者规则准入后的程序事实回退文本；缺记录时如实说明。缓存携带Policy、硬约束验证、解释准入和检查记录，不能凭几个摘要指标补写新的到发时刻。Web缺少方案说明时保持为空，不独立生成默认方案。

## 2026-10-07 请求预算与SSE阶段通知

`LLMAgent.handle`新增可选内部参数`cancel_event`（threading.Event）及`progress_callback`（接收stage/status/message字典）。预算采用单调时钟；嵌套调用沿用较早截止时刻，锁等待检查取消，模型在token边界检查停止，返回前拒绝预算外结果。`computation_time`包含锁等待与意图识别。默认聊天300秒、Web多轮工作流120秒保持原配置。

SSE 新增 `type=stage`。stage 为 intent、answer、L1–L4 或 fallback，status 为 running 或 completed，工作流另附 attempt。completed 表示该阶段调用返回，Policy 准入单独判定。当前终态见[聊天与工具契约](#聊天与工具契约)。客户端未收到终态即断流应提示失败。

取消为协作式停止，不能强制中断一个GPU forward、检索编码或原生求解器。页面“停止”表示停止接收并请求后台退出，不能承诺立即释放计算资源。实际时延与边界详见datasets/task_routing_l4_20261006/acceptance_20261007中的原始证据。

L1操作向量缓存在`.runtime_cache/operation_embeddings.npz`，与训练/论文索引分开。复用前检查嵌入权重与编码参数身份、设备、文档内容及顺序、维度、向量摘要和有限值；无效缓存重新计算。缓存写入失败继续使用本次已计算向量；不修改检索融合权重或L1系统提示。
# 2026-10-07 续验补充：字段与失败处理

旧结构化 /api/dispatch 的 delay_config 每项可包含完整 ISO 日期时间 timestamp；缺省为服务器接收时间。Web 保留所有校验后的事件，affected_trains 从事件去重派生；delay_seconds 为正整数秒，例如90秒对应1.5分钟。工厂的单故障快捷方法仍为单事件方法，Web 不再让它丢弃列表中的后续事件。事件时间不以未经声明的 event_time 参数代替。

仅完整匹配“请解释/说明/比较/对比刚才的调度方案”等既有说明请求，直接读取本会话已准入且解释检查通过或已采用程序事实回退的文本；无可复用结果时明确提示。混合新调度要求仍执行意图识别，不以旧方案替代新计算。滚动重置采用页面内确认/取消控件，已存档文件不随状态重置删除。

L1 若返回已知站码而规范站名为空，程序按项目站码映射补齐站名；grounding 后再次核对必需字段，缺失则撤销完整/可调度标志。v5 权重和 L1 系统提示未变，程序逻辑已调整。

L2 非法 JSON 或没有合法 solver_names 的响应进入既有轮数上限内的格式重试；solver_roles 应为 JSON 对象。耗尽轮数返回失败，超时继续向外传播。Portfolio 必要查询由程序执行并记录 program_prequery 身份，不能冒称模型主动调用。

历史验收早期使用基础配置 timeouts.agent=300秒、timeouts.workflow=120秒及独立进程3600秒覆盖。当前Windows实际文件覆盖已改为3600秒，普通启动使用下文“当前Windows等待配置”，不再采用测试预算替换。结构化延误事件保留每项实际日期、位置、车次及秒转分钟的小数值，未提供的区间不补造。

滚动时域仅将有正延误的列车计入延误数量；车站查询序列化实际 current_arrival/current_departure。重置、存档与新增事件互斥，网络失败显示可见提示，重置成功清除旧查询结果。共享滚动状态仍适用于当前单操作员项目仿真，未实现多人状态隔离。

### 2026-10-08 L1具体故障证据条件
模型构卡与规则回退使用相同证据条件：输入只给“突发故障”时具体fault_type保留未知；不凭“降雨”推出暴雨、不凭“信号设备”推出信号故障。具体中文标签或独立枚举代码可被保留。此有限文本检查未证明复杂否定、条件句及多故障描述全部正确。L1权重及系统提示身份未改变。

### 2026-10-08 公开准入与问答终态
SSE与普通agent_chat重型成功结果公开转发已有policy_decision、validation_result、explanation_admitted、explanation_validation；三个肯定条件（Policy accept、is_valid=true、explanation_admitted=true）缺一则不发布成功方案。字段缺失不补默认值。已检查说明复用还转发原准入元数据，使用深复制避免调用方改变会话内记录。

领域QA引用归一仅匹配本次来源ID、标题及定位；可归一与来源标题年份、PDF页码和完整表名一致的格式，错误年份/页码/表号、未知标识或多余元数据仍拒绝。仅删除输出末尾已知<|im_end|>边界标记。这个检查验证来源身份，不验证任意回答语义。证据检查不通过时展示可恢复输入/缩小问题/重试的状态，不展示草稿。页面收到结果后按实际返回类型显示问答/查询/方案终态，不凭回放虚构实时四层完成进度。

2026-10-08最终界面：结果与依据直接展示三项已有准入记录、验证范围及程序事实说明来源；候选比较不将Pareto当逐项准入。回答/查询/调度标题按返回类型区分，完成后处理记录折叠且可展开，避免模型/工具过程覆盖最终内容；字段缺失不補默认恢复率、车站压力或FCFS，风险文本按普通文字转义。

### 当前Windows等待配置（2026-10-08）
本机实际完整请求观测超过基础配置300/120秒；按用户允许不受旧时间预算限制的要求，dispatch_env.local.yaml覆盖timeouts.agent/workflow为3600秒。普通启动读取这一实际本机配置；基础dispatch_env.yaml保留300/120秒。当前功能测试不再覆盖进程预算，但合成事故案例仍隔离。放宽等待不等于实时性能通过；更换设备后按实际测量调整本机覆盖值。修改后重启服务，环境变量仍可能覆盖文件值。

### 完整案例来源与区间位置（2026-10-08）
CaseManager.get_case_stats的total_cases按有效完整active记录计数；indexed_case_count与indexed_active_case_count分别披露索引项及未删除索引数，missing_source_case_ids和index_consistent披露来源差异。当前实际索引17项、完整active记录1条，16项缺来源；不改历史索引、不由摘要补造完整记录。CaseRetriever及案例RAG按完整有效来源过滤，删除/失效/无来源的冻结摘要不作为案例候选；保留有效摘要时标明“历史案例索引摘要（非完整记录）”。

区间DelayLocation使用location_type=section、station_code=入口站、section_id=入口站-下一站；求解器核对列车相邻站序。未知位置、不相邻区间及冲突站码拒绝，不将区间字符串当作车站。当前语义为给定预计延误注入下游站的项目仿真。

### 指标版本与工作台口径（2026-10-09）
当前契约为karail_timetable_metrics_20261009，完整公式见[METRIC_CONTRACT.md](METRIC_CONTRACT.md)。主界面平均采用固定参与列车集合的最大出发延误均值；历史avg字段不混用。区段末站指标核对到达时刻，车站计数不称并发压力，无受影响列车沿程改善率为null。普通HTTP/比较HTTP/SSE共享metric_payload；结构化dispatch同时保留nested skill_result兼容。公开调度成功须同时具备Policy accept、项目验证is_valid=true和explanation_admitted=true。

## 滚动调度与会话

滚动表单、确认与归档、指标单位和求解器比较范围见[滚动时域调度](ROLLING_HORIZON_SCHEDULER.md)。会话准入、纠正、取消和历史恢复见 [Web 请求生命周期](../web/README.md#会话请求生命周期)。`events` 和 `workbench` 的 `after` 游标范围为 0 至 2⁶³−1，越界返回 HTTP 400。
