# TTR-ORDER-AUDIT-01 审计摘要

| 必答问题 | 当前结论 |
|---|---|
| 八算法是否遵守P_FIXED输入资源顺序 | PASS：本轮可执行合成例与既有相关测试范围内成立；输入指编译后的ProblemSpec.fixed_orders，不是原CSV每站各自排序。 |
| 独立产品validator是否拦截区间入口/出口反序 | PASS：直接对抗及八公开入口故障注入均拒绝；不等于所有顺序合同均完整。 |
| 哪些算法真正修改资源队列 | MaxDelayFirst、ILS、ALNS、GA、PSO，均有原生P_ORDER四站换序与后续队列实际输出。 |
| 哪些只调整时刻/局部优先级 | FCFS固定队列传播并保留计划时长下限；MIP固定队列整数时刻优化；Hierarchical固定队列完整模型窗口冻结。五启发式在P_FIXED也不能换序。GA/PSO的编码是优先级，最终通过局部交换改变显式队列，并非全局排列变量。 |
| 哪些不支持P_ORDER、是否明确拒绝 | FCFS、MIP、Hierarchical：UNSUPPORTED_AS_DECLARED，当前入口实际拒绝，无静默成功回退证据。 |
| 许可换序后下游队列是否同步 | PASS：四站例S1后及S2后均B/A，S0后仍A/B；未把整走廊强制为单一顺序。 |
| 未许可站换序的最终准入是否完整 | FAIL：ORD-001，P_ORDER无共同前序资源的边界锚定缺失，五公开入口故障注入接受未许可S0首区间反序。 |
| 真实站场越行是否验证 | NOT_ESTABLISHED：只有合成具名宏观轨道及non_conflicting_routes输入声明，没有真实站场拓扑/进路冲突证据。 |
| 是否修改生产代码 | NO；最终以FINAL_INTEGRITY.json对全部4047既有项目文件及Git身份复查为准。 |
| 下一步 | P0先补ORD-001边界顺序准入；P2将真实换序/入口边界/故障注入与回滚用例纳入长期回归；本轮不进入整改。 |

## 结果与证据边界

当前分支codex/ttr-solvers-correctness-20261013，HEAD=9301b066d1c257e6fd71424c78d31cd9879d3589，工作区原有未提交内容继续保留。旧公平报告标注ff0d9d32fb92989e7909698ec50b55715a842b56，不作为当前身份。当前“P_FIXED八算法、P_ORDER五启发式/三不支持”的能力边界仍有实测支持，但新增的准入缺口不能被旧报告通过结论覆盖。

既有16项测试通过，记录187条公开接口调用，含故障注入、参数拒绝与正常求解；不是187个纯原生算法样本。另将既有许可换序专项的try_reorder临时替换为恒False，测试仍通过，实际触发该替身438次，构成ORD-002覆盖缺口证据。

T01—T12审计有230条分项记录：184 PASS、10 FAIL、36 UNSUPPORTED_AS_DECLARED。10条FAIL为同一ORD-001根因的5次直接validator检查及5次公共最终门故障注入，不是10个独立缺陷；36条不支持记录复用3次真实P_ORDER拒绝，不代表36次原生执行。单独归档的公开solve索引124条，其中121次返回候选、3次明确不支持；其他故障注入/重入/算子调用另有完整文件，不能把索引长度当全部执行次数。

所有分项均保留输入、时刻、显式队列、产品结论及独立结论。另有13条诊断：8算法未知profile明确拒绝；5启发式存在合法换序见证却在原固定队列初始化失败时返回NO_SOLUTION_FOUND，证书明确P_ORDER_NOT_EXHAUSTED。这是当前局部搜索的适用限制，没有冒称全排序空间不可行。

## 主要数学与实现解释

传播器按每个真实共享的宏观区间资源建显式队列，区间入口发车和出口到达使用同一列车顺序；未许可中间站将该相对顺序传给下一共享资源，许可站可以形成新的局部队列。因此既不是各站完全独立排序，也不是全线路无条件一个排列。GA/PSO相同优先级相对关系可映射到相同队列：本例[0.1,0.9]和[0.2,0.8]得到B/A及1320秒，[0.9,0.1]及平局保留A/B及2460秒；这只是本合成模型的目标值，不是实际列车性能排名。

产品validator不调用传播图，直接重建事件顺序和不等式；C020运行时阻断传播图函数后产品validator仍能工作。但P_ORDER初始边界没有共同前序资源时，它没有对输入队列变化核验许可，不能称作完整顺序合同独立验收。

失败交换的时刻、队列与原生实例完整可序列化状态在五种启发式冻结/取消路径均恢复。MIP仅对固定资源队列时刻模型声明最优；Hierarchical外部边界不完整拒绝的既有行为保留，当前31站内部窗口测试保留窗口外FCFS事件、完整资源边和全模型复核，metadata不宣称全局最优。

算法搜索能力、宏观模型可行性与真实铁路可执行性三者分开。没有进行真实站场越行认证、模型训练、界面改造或性能排名。本轮仅审计；脚本、fixture和日志按任务书保留在新审计目录。

## 交付入口

- CODE_PATH_AUDIT.csv：124条源码路径/行号/动态证据关联。
- SOLVER_CAPABILITY_MATRIX.csv：八算法、profiles、T01—T12与准入缺口。
- FINDINGS.md（Windows大小写不敏感，与工作记录findings.md为同一文件）、REPAIR_BACKLOG.md。
- TEST_PLAN.md、test_results.json、existing_test_results.json、additional_diagnostics.json及test_evidence/。
- command_log.md、command_records.jsonl、environment.json、baseline_files.json、FINAL_INTEGRITY.json、evidence_manifest.json。

审计过程限制：启动前只读规则读取与首次启动器拒绝的部分精确时间未预先捕获，日志如实标NOT_CAPTURED，不用推测补齐。C001的原始STOP是新辅助程序扫描根目录错误；safety_guard_diagnosis.json及后续逐命令哈希复查证明没有生产漂移。C018括号语法错误、C021导航类选择错误均仅在本审计辅助程序，失败日志保留。并发读取命令的files_created为各自时间窗口目录增量，可能包含另一并发命令的新审计产物；不把该列表解释为单独作者归属。
