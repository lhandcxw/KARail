# KARail 记忆契约与产品接线

后续模型容量检查采用实际 tokenizer 与显式历史边界，详见 [状态与入口治理](HARNESS_STATE_AND_ENTRY_GOVERNANCE.md)。本文件中的 7000 字符记忆选择预算仍保留；它不等同于模型 token 窗口，也不授予删除当前事实的权限。

更新：2026-11-05。已确认 C42：自动归档人工确认提交的任务，作为可检索历史参考，不替代新任务事实或程序验证。

## 三类记忆及存储责任

| 类别 | 来源与实际读取 | 用途与边界 |
|---|---|---|
| 短期会话 | 现有 ConversationStore，先核对 owner／session，仅取 completed 轮次；最多 8 条消息、3000 字符 | 保留用户原文和回复，不保存可变全局 Agent 会话；不足容量时不裁剪半条消息 |
| 临时／工作记忆 | task_id、run_id、input_version、workspace_version、流程契约及原生检查点引用 | 原图中的事故卡、快照、L2／L3／L4 产物继续由既有检查点保存。当前输入版本引用不进入跨任务语义搜索，也不复制一套流程状态 |
| 长期知识／经验 | 原有领域知识检索；tasks.sqlite3 中 `memory_episodes` 的已确认任务摘要 | 经验先按 owner 过滤，再通过现有 HybridSearcher、BGE-M3、VectorStore 排序。原始知识文件及索引不被经验归档改写 |

入口是 `MemoryService.context()`，输出契约 `karail_memory_context_v1`。短期与工作记忆按会话／版本精确读取；长期经验使用混合检索。当前不把所有记忆都强制转为向量检索。

## 写入边界

1. 候选先通过项目程序约束和 PolicyEngine；人工以修订号、候选 SHA256、幂等命令确认。
2. `EffectiveWorkspace.confirm()` 生成程序摘要，`WorkspaceStore.commit_task()` 在同一事务内写入有效图版本、任务 completed、经验与 `memory_archived` 事件。经验写入失败时该事务回滚；此性质有受控故障回归。
3. 经验主键由 task_id＋committed_version 确定；重复确认不新增记录。原文 content_sha256 和候选摘要分别保留；已确认记录不允许静默重写。
4. 经验包含事故场景、时长口径、位置、方法、目标、宏观模型范围与汇总指标；逐车时刻表和逐车延误数组仍在完整候选中。指标是相对原计划的正出发延误，包含基准模型调整，不能全部归因于本次事故。
5. `MemoryService.synchronize()` 可补归档该 owner 的旧已确认任务；无法读取候选或校验失败时列为 pending。未确认、失败、终止任务不作为已确认经验。

向量不在提交事务中计算。`memory_vectors` 用内容指纹和实际嵌入模型身份分区，是可重建缓存；`memory_episodes` 是用户运行记录，不能按缓存删除。两表均在现有 tasks.sqlite3，无新增独立权威数据库。

## 读取与模型上下文

`DispatchService` 向绑定工作区版本的 L2 规划服务提供 memory_context。L2 保留既有知识检索一次，将它的实际证据回填统一记忆包；不重复查一份知识来冒充规划依据。原始调度输入、显式目标、快照求解器契约继续单独提供。

`build_memory_prompt()` 选择完整经验记录和完整会话消息，结构化负载上限 7000 字符，并保存实际注入的 episode_ids／turn_ids／数量。该上限按字符计，不是 tokenizer token 上限。检索返回与实际注入分别记录，不能以“检索命中”证明内容已进入提示。

经验来源带 MEM 引用、已提交版本、任务 ID、内容 SHA256、约束指纹及 advisory_only。语义相关不表示新任务满足相同约束。嵌入或混合检索不可用时明确返回 `degraded / keyword_fallback` 和原因；不以关键词结果冒充向量结果。

这里记录的是提示输入及程序证据，不宣称能观测或验证模型内部思考。

## HTTP 与展示

- `GET /api/dispatch/tasks/{id}/memory`：读取当前任务输入版本实际保存的 L2 记忆包，返回 run_id、input_version、task_revision；未经过 L2 时为 not_recorded。
- `POST /api/dispatch/tasks/{id}/memory/search`：接收非空 query 原文，最长 8000 字符；即时检索返回 preview_only，不重算任务、不改写检查点。省略 query 时由后端使用该任务原文。
- 两入口均先核对任务 owner；已记录上下文的读取再次检查任务修订号。确认之后读取仍返回当时的 L2 包，不用新的经验库重写历史依据。
- `memory_evidence.js` 只以文本展示后端原包与来源，区分实际使用和即时预览。任务版本变化清空旧展示；过期响应不得替换当前版本证据。

## 验证范围

原始真实主路由收据：[memory_mainline_20261105_run1/summary.json](validation/memory_mainline_20261105_run1/summary.json)：17 项检查、4 次物理生成通过；随后发现逐车指标数组占据摘录，已将归档指标收敛为标量并补真实确认回归。[精简后复验](validation/memory_mainline_20261105_final/summary.json) 19 项检查、4 次物理生成全部通过，耗时 382.790 秒；137 项 harness、16 项求解器检查通过，前端与 HTTP 范围见 [五模块记录](HARNESS_CAPABILITIES.md)，未覆盖初轮收据。

现有 CaseManager／训练案例库没有被本轮经验归档替换。动态遗忘、长对话自动压缩、跨 owner 共享经验与人工编辑经验尚未开放。
