# TTR-TIM001-PROD-FIX-01 最终验收

最终状态：**PASS**。六道求解器门禁顺序通过；随后完成阶段C准备包，未执行阶段C建模审计或修改。该结论仅覆盖当前声明能力、宏观合同及本任务实际执行用例，不表示任意输入或铁路物理资源模型已经证明正确。

任务目录：D:/my-project/railway_dispatch/docs/ttr_tim001_prod_fix_20261019_1045。分支codex/ttr-solvers-correctness-20261013，HEAD 9301b066d1c257e6fd71424c78d31cd9879d3589，包含原有dirty工作区。

## 最小生产修改

唯一生产文件为solver/base.py，try_reorder第809—811行。保留RuntimeStop和ProblemError原行为，普通Exception恢复候选时刻与.orders后使用裸raise；不捕获BaseException，不更改validator、约束、参数、数据、目标、接口或其他算法。

```diff
--- a/railway_dispatch/solver/base.py
+++ b/railway_dispatch/solver/base.py
@@ -806,4 +806,7 @@
         except ProblemError:
             schedule.clear(); schedule.update(backup)
             return False
+        except Exception:
+            schedule.clear(); schedule.update(backup)
+            raise
         return True
```

原位字节插入3行、101bytes，CRLF保持；未覆盖整文件。补丁前40272bytes / SHA256 d19f5ea32de734656e1b0c9f7685172aa742f36f9883bdf5be2db47ba951d88c；补丁后40373bytes / SHA256 211c825494a92bb73097679e8ded5d7273fee7ed98fb4de021df44033100cdbc，与上轮已验证的隔离最小补丁相同。

## 红灯与绿灯

Gate0：当前生产代码、合法合成四站初始候选，测试专用validator故障在候选提交前抛出RuntimeError。原异常实例向上传播，时刻不变而S1出资源及下游队列已改，完整状态和独立判定不一致。运行器exit0表示成功复现预期红灯；缺陷候选本身仍标FAIL，未计为合同PASS。

Gate1：同一输入、同一故障注入反例连续2次PASS。全部时刻、全部.orders及完整native/candidate快照恢复，产品与独立checker均与调用前一致；原RuntimeError实例保留，最后traceback帧为fault_in_validator。异常没有转换成success=true。

完整输入、spec、前后时刻/队列及异常traceback见TIM001_REPRO_BEFORE.json、TIM001_REGRESSION_AFTER.json；聚焦快照见TIM001_CLOCK_AND_QUEUE_SNAPSHOTS.json。两次补丁后最小回归不重复计入194项。

## 分类计数

|执行组|实际执行|PASS|FAIL|BLOCKED_ENVIRONMENT|UNSUPPORTED_AS_DECLARED|NOT_RUN|TEST_DESIGN_BLOCKED|
|---|---:|---:|---:|---:|---:|---:|---:|
|原调时130＋联合64|194|191|0|0|3|0|0|
|旧核心|16|16|0|0|0|0|0|
|旧顺序专项|41|41|0|0|0|0|0|
|Gate4范围内重跑|53|50|0|0|3|0|0|

逐例原始记录和证据/日志路径：TEST_RESULTS.json。原194逐例前后比较：TEST_CASE_COMPARISON.csv；194身份匹配见TEST_ID_COMPARISON.json。OBJ同一审计ID有三种目标，比较身份包含objective，不合并用例。

仅变化五项：J08V的alns、ga、ils、max-delay-first、pso均FAIL→PASS，其余189项状态未变。三项不支持为T8的fcfs、mip、hierarchical在P_ORDER明确拒绝，不能当作具备换序能力。Gate4是按规定对原断言的53次新执行，含24个独立目标重算、8个固定序、5个许可换序、5个异常回滚、8个公开异常/重新进入、3个声明拒绝；独立列组，不扩大194项计数。

旧核心16项当前实际执行，含HiGHS/CBC和三个目标；旧顺序41项原测试正文/断言保持字节一致，新runner只适配输出和导入。**其中Phase3 test_14_existing_related仍读取其原有历史核心/全项目对照记录**，本轮重新执行的是该历史门禁断言，不是全项目历史实验。其他当前接口/原生合同断言实际执行；当前核心已另行完整执行16项。历史宽范围实验、环境阻塞及旧失败未重跑、未改标；本轮这部分为NOT_RUN（不并入规定测试组的0未运行计数）。

## 工作区与证据完整性

PRECHECK与旧审计参考的分支、HEAD、base.py大小/哈希及目标上下文一致，未发生基线不匹配。保护11114个既有文件；除授权base.py补丁外另11113个文件字节不变，旧审计/隔离副本/原测试证据均保留。Git status --short从1301变1302行，增加的是原先clean的solver/base.py修改；不同口径的porcelain含全部未跟踪文件数量保留在B004/F204日志，不混同changed-path数。排除本任务目录和授权base.py后，前后所有status行相同；暂存diff、分支及HEAD相同。详见FINAL_INTEGRITY.json与SOURCE_HASHES_AFTER.json。

没有清理、删除、重置、覆盖旧文件、安装依赖、暂存、提交或推送。所有新报告/日志/测试均在本任务目录。Git只读diff输出的既有LF/CRLF警告原文保留；完整字节核对没有对应意外修改。命令实际起止、退出码、argv、cwd、环境与原stdout/stderr见COMMANDS.md、commands.jsonl和logs。首次只读工具chunk bbe446没有预捕获完整起止；该限制保留，未补造时间。辅助只读文件查询在会话工具记录中；规定测试和重要执行均有本任务命令日志。

交付检查C002曾exit1：历史对照项Phase3 test14的core_phase3/tests.json等3个相对路径被误按本轮目录解析。这是新交付辅助脚本的引用解析问题，未触发生产或测试断言变化；原始路径保留，并在TEST_RESULTS.json增加resolved_evidence_paths指向原历史目录。C002及F201—F206原日志保留，C003与F301—F306为独立复核记录。Gate0—5规定测试命令均exit0，不把本次交付辅助失败隐去或重标成生产测试失败。

## 阶段C准入及准备结果

SOLVER_ACCEPTANCE.json在Gate5通过后于10:56生成；C001于11:01开始准备，满足先验收再准备。stage_c_preparation包含SOLVER_BASELINE.md、STAGE_C_SCOPE.md、DATA_AND_COMPILER_INVENTORY.csv、CONSTRAINT_TRACEABILITY.csv、STAGE_C_TEST_PLAN.md。25条数据/编译记录、13条约束/目标溯源、12个后续用例设计，均为盘点和计划；生产模型、编译器及真实输入未修改。

原顺序回归input_mapping.json核对147列车/1485记录事件/1338相邻运行/12资源；独立canonical编译重建一致，但原图按各区段发车独立排序与编译序存在10资源/326资源内车对关系差异。该差异来自现有进入先后/到达优先编译政策，不在本轮判为已解决的建模问题；阶段C须核对意图及其可行域影响。

min_running_time_matrix.csv为12行分钟数据，当前compile_problem运行下限直接来自逐车run_minima或计划时长比例；资料盘点明确来源分离，未更改权威优先级。station_1—13逐站映射、名义股道总数及宏观固定分配入口已列出。11站来源引用旧工作簿单元格证据，本轮只核对工作簿当前字节SHA与历史一致，未重新解析单元格。杜家坎0与安阳东4仍无该表数值来源，方向容量、有效期、进路兼容未核验。SOURCE_NOT_VERIFIED保持在全部未核实论文来源字段，未编造文献或行业标准。

当前FCFS计划时长下限、启发式额外阈值、MIP/启发式搜索空间和Hierarchy窗口差异已冻结说明；内部/公开校验共用validator，独立checker共享ProblemSpec的风险列入后续外部手算设计。尚未认证真实闭塞、进路、物理股道与越行安全，不给出性能排名或“八求解器完全正确”结论。

## 原194项逐例状态索引

完整expected/actual、日志和JSON证据路径见TEST_CASE_COMPARISON.csv；下表列出每个唯一测试身份与前后状态。

|test ID|solver|profile|objective（仅OBJ）|before|after|
|---|---|---|---|---|---|
|BACKEND|mip|P_FIXED||PASS|PASS|
|CFG|alns|P_FIXED||PASS|PASS|
|CFG|fcfs|P_FIXED||PASS|PASS|
|CFG|ga|P_FIXED||PASS|PASS|
|CFG|hierarchical|P_FIXED||PASS|PASS|
|CFG|ils|P_FIXED||PASS|PASS|
|CFG|max-delay-first|P_FIXED||PASS|PASS|
|CFG|mip|P_FIXED||PASS|PASS|
|CFG|pso|P_FIXED||PASS|PASS|
|E2E|alns|P_FIXED||PASS|PASS|
|E2E|fcfs|P_FIXED||PASS|PASS|
|E2E|ga|P_FIXED||PASS|PASS|
|E2E|hierarchical|P_FIXED||PASS|PASS|
|E2E|ils|P_FIXED||PASS|PASS|
|E2E|max-delay-first|P_FIXED||PASS|PASS|
|E2E|mip|P_FIXED||PASS|PASS|
|E2E|pso|P_FIXED||PASS|PASS|
|OBJ|alns|P_FIXED|min_avg_delay|PASS|PASS|
|OBJ|alns|P_FIXED|min_max_delay|PASS|PASS|
|OBJ|alns|P_FIXED|min_total_delay|PASS|PASS|
|OBJ|fcfs|P_FIXED|min_avg_delay|PASS|PASS|
|OBJ|fcfs|P_FIXED|min_max_delay|PASS|PASS|
|OBJ|fcfs|P_FIXED|min_total_delay|PASS|PASS|
|OBJ|ga|P_FIXED|min_avg_delay|PASS|PASS|
|OBJ|ga|P_FIXED|min_max_delay|PASS|PASS|
|OBJ|ga|P_FIXED|min_total_delay|PASS|PASS|
|OBJ|hierarchical|P_FIXED|min_avg_delay|PASS|PASS|
|OBJ|hierarchical|P_FIXED|min_max_delay|PASS|PASS|
|OBJ|hierarchical|P_FIXED|min_total_delay|PASS|PASS|
|OBJ|ils|P_FIXED|min_avg_delay|PASS|PASS|
|OBJ|ils|P_FIXED|min_max_delay|PASS|PASS|
|OBJ|ils|P_FIXED|min_total_delay|PASS|PASS|
|OBJ|max-delay-first|P_FIXED|min_avg_delay|PASS|PASS|
|OBJ|max-delay-first|P_FIXED|min_max_delay|PASS|PASS|
|OBJ|max-delay-first|P_FIXED|min_total_delay|PASS|PASS|
|OBJ|mip|P_FIXED|min_avg_delay|PASS|PASS|
|OBJ|mip|P_FIXED|min_max_delay|PASS|PASS|
|OBJ|mip|P_FIXED|min_total_delay|PASS|PASS|
|OBJ|pso|P_FIXED|min_avg_delay|PASS|PASS|
|OBJ|pso|P_FIXED|min_max_delay|PASS|PASS|
|OBJ|pso|P_FIXED|min_total_delay|PASS|PASS|
|T0|alns|P_FIXED||PASS|PASS|
|T0|fcfs|P_FIXED||PASS|PASS|
|T0|ga|P_FIXED||PASS|PASS|
|T0|hierarchical|P_FIXED||PASS|PASS|
|T0|ils|P_FIXED||PASS|PASS|
|T0|max-delay-first|P_FIXED||PASS|PASS|
|T0|mip|P_FIXED||PASS|PASS|
|T0|pso|P_FIXED||PASS|PASS|
|T10|alns|P_FIXED||PASS|PASS|
|T10|fcfs|P_FIXED||PASS|PASS|
|T10|ga|P_FIXED||PASS|PASS|
|T10|hierarchical|P_FIXED||PASS|PASS|
|T10|ils|P_FIXED||PASS|PASS|
|T10|max-delay-first|P_FIXED||PASS|PASS|
|T10|mip|P_FIXED||PASS|PASS|
|T10|pso|P_FIXED||PASS|PASS|
|T11|alns|P_FIXED||PASS|PASS|
|T11|fcfs|P_FIXED||PASS|PASS|
|T11|ga|P_FIXED||PASS|PASS|
|T11|hierarchical|P_FIXED||PASS|PASS|
|T11|ils|P_FIXED||PASS|PASS|
|T11|max-delay-first|P_FIXED||PASS|PASS|
|T11|mip|P_FIXED||PASS|PASS|
|T11|pso|P_FIXED||PASS|PASS|
|T1|alns|P_FIXED||PASS|PASS|
|T1|fcfs|P_FIXED||PASS|PASS|
|T1|ga|P_FIXED||PASS|PASS|
|T1|hierarchical|P_FIXED||PASS|PASS|
|T1|ils|P_FIXED||PASS|PASS|
|T1|max-delay-first|P_FIXED||PASS|PASS|
|T1|mip|P_FIXED||PASS|PASS|
|T1|pso|P_FIXED||PASS|PASS|
|T2|alns|P_FIXED||PASS|PASS|
|T2|ga|P_FIXED||PASS|PASS|
|T2|ils|P_FIXED||PASS|PASS|
|T2|max-delay-first|P_FIXED||PASS|PASS|
|T2|pso|P_FIXED||PASS|PASS|
|T3|alns|P_FIXED||PASS|PASS|
|T3|ga|P_FIXED||PASS|PASS|
|T3|ils|P_FIXED||PASS|PASS|
|T3|max-delay-first|P_FIXED||PASS|PASS|
|T3|pso|P_FIXED||PASS|PASS|
|T4OP|alns|P_FIXED||PASS|PASS|
|T4OP|ga|P_FIXED||PASS|PASS|
|T4OP|ils|P_FIXED||PASS|PASS|
|T4OP|max-delay-first|P_FIXED||PASS|PASS|
|T4OP|pso|P_FIXED||PASS|PASS|
|T4|alns|P_FIXED||PASS|PASS|
|T4|fcfs|P_FIXED||PASS|PASS|
|T4|ga|P_FIXED||PASS|PASS|
|T4|hierarchical|P_FIXED||PASS|PASS|
|T4|ils|P_FIXED||PASS|PASS|
|T4|max-delay-first|P_FIXED||PASS|PASS|
|T4|mip|P_FIXED||PASS|PASS|
|T4|pso|P_FIXED||PASS|PASS|
|T5|alns|P_FIXED||PASS|PASS|
|T5|fcfs|P_FIXED||PASS|PASS|
|T5|ga|P_FIXED||PASS|PASS|
|T5|hierarchical|P_FIXED||PASS|PASS|
|T5|ils|P_FIXED||PASS|PASS|
|T5|max-delay-first|P_FIXED||PASS|PASS|
|T5|mip|P_FIXED||PASS|PASS|
|T5|pso|P_FIXED||PASS|PASS|
|T6C|alns|P_FIXED||PASS|PASS|
|T6C|fcfs|P_FIXED||PASS|PASS|
|T6C|ga|P_FIXED||PASS|PASS|
|T6C|hierarchical|P_FIXED||PASS|PASS|
|T6C|ils|P_FIXED||PASS|PASS|
|T6C|max-delay-first|P_FIXED||PASS|PASS|
|T6C|mip|P_FIXED||PASS|PASS|
|T6C|pso|P_FIXED||PASS|PASS|
|T6|alns|P_FIXED||PASS|PASS|
|T6|fcfs|P_FIXED||PASS|PASS|
|T6|ga|P_FIXED||PASS|PASS|
|T6|hierarchical|P_FIXED||PASS|PASS|
|T6|ils|P_FIXED||PASS|PASS|
|T6|max-delay-first|P_FIXED||PASS|PASS|
|T6|mip|P_FIXED||PASS|PASS|
|T6|pso|P_FIXED||PASS|PASS|
|T7|alns|P_FIXED||PASS|PASS|
|T7|fcfs|P_FIXED||PASS|PASS|
|T7|ga|P_FIXED||PASS|PASS|
|T7|hierarchical|P_FIXED||PASS|PASS|
|T7|ils|P_FIXED||PASS|PASS|
|T7|max-delay-first|P_FIXED||PASS|PASS|
|T7|mip|P_FIXED||PASS|PASS|
|T7|pso|P_FIXED||PASS|PASS|
|T9|hierarchical|P_FIXED||PASS|PASS|
|VALIDATOR|shared|P_FIXED||PASS|PASS|
|DECODER|ga|P_ORDER||PASS|PASS|
|DECODER|pso|P_ORDER||PASS|PASS|
|J01|alns|P_FIXED||PASS|PASS|
|J01|fcfs|P_FIXED||PASS|PASS|
|J01|ga|P_FIXED||PASS|PASS|
|J01|hierarchical|P_FIXED||PASS|PASS|
|J01|ils|P_FIXED||PASS|PASS|
|J01|max-delay-first|P_FIXED||PASS|PASS|
|J01|mip|P_FIXED||PASS|PASS|
|J01|pso|P_FIXED||PASS|PASS|
|J02|alns|P_ORDER||PASS|PASS|
|J02|ga|P_ORDER||PASS|PASS|
|J02|ils|P_ORDER||PASS|PASS|
|J02|max-delay-first|P_ORDER||PASS|PASS|
|J02|pso|P_ORDER||PASS|PASS|
|J03|alns|P_ORDER||PASS|PASS|
|J03|ga|P_ORDER||PASS|PASS|
|J03|ils|P_ORDER||PASS|PASS|
|J03|max-delay-first|P_ORDER||PASS|PASS|
|J03|pso|P_ORDER||PASS|PASS|
|J04|alns|P_ORDER||PASS|PASS|
|J04|ga|P_ORDER||PASS|PASS|
|J04|ils|P_ORDER||PASS|PASS|
|J04|max-delay-first|P_ORDER||PASS|PASS|
|J04|pso|P_ORDER||PASS|PASS|
|J05|alns|P_ORDER||PASS|PASS|
|J05|ga|P_ORDER||PASS|PASS|
|J05|ils|P_ORDER||PASS|PASS|
|J05|max-delay-first|P_ORDER||PASS|PASS|
|J05|pso|P_ORDER||PASS|PASS|
|J06|alns|P_FIXED||PASS|PASS|
|J06|fcfs|P_FIXED||PASS|PASS|
|J06|ga|P_FIXED||PASS|PASS|
|J06|hierarchical|P_FIXED||PASS|PASS|
|J06|ils|P_FIXED||PASS|PASS|
|J06|max-delay-first|P_FIXED||PASS|PASS|
|J06|mip|P_FIXED||PASS|PASS|
|J06|pso|P_FIXED||PASS|PASS|
|J07|alns|P_ORDER||PASS|PASS|
|J07|ga|P_ORDER||PASS|PASS|
|J07|ils|P_ORDER||PASS|PASS|
|J07|max-delay-first|P_ORDER||PASS|PASS|
|J07|pso|P_ORDER||PASS|PASS|
|J08P|alns|P_FIXED||PASS|PASS|
|J08P|fcfs|P_FIXED||PASS|PASS|
|J08P|ga|P_FIXED||PASS|PASS|
|J08P|hierarchical|P_FIXED||PASS|PASS|
|J08P|ils|P_FIXED||PASS|PASS|
|J08P|max-delay-first|P_FIXED||PASS|PASS|
|J08P|mip|P_FIXED||PASS|PASS|
|J08P|pso|P_FIXED||PASS|PASS|
|J08V|alns|P_ORDER||FAIL|PASS|
|J08V|ga|P_ORDER||FAIL|PASS|
|J08V|ils|P_ORDER||FAIL|PASS|
|J08V|max-delay-first|P_ORDER||FAIL|PASS|
|J08V|pso|P_ORDER||FAIL|PASS|
|J08|alns|P_ORDER||PASS|PASS|
|J08|ga|P_ORDER||PASS|PASS|
|J08|ils|P_ORDER||PASS|PASS|
|J08|max-delay-first|P_ORDER||PASS|PASS|
|J08|pso|P_ORDER||PASS|PASS|
|T8|fcfs|P_ORDER||UNSUPPORTED_AS_DECLARED|UNSUPPORTED_AS_DECLARED|
|T8|hierarchical|P_ORDER||UNSUPPORTED_AS_DECLARED|UNSUPPORTED_AS_DECLARED|
|T8|mip|P_ORDER||UNSUPPORTED_AS_DECLARED|UNSUPPORTED_AS_DECLARED|
