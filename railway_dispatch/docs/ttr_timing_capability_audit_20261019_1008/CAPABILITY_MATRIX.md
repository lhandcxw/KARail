# 当前生产能力与边界（实际测试）

|算法|传播|主动停站压缩|主动区间压缩|主动调序|普通validator异常事务|
|---|---|---|---|---|---|
|fcfs|YES|NO|NO|UNSUPPORTED P_ORDER|public fail-closed cases passed|
|mip|YES|YES via integer variables|YES via integer variables|UNSUPPORTED P_ORDER|public fail-closed cases passed|
|max-delay-first|YES|YES shared native operator|YES shared native operator|YES internal licensed|FAIL TIM-001|
|hierarchical|YES|YES via integer variables|YES via integer variables|UNSUPPORTED P_ORDER|public fail-closed cases passed|
|ils|YES|YES shared native operator|YES shared native operator|YES internal licensed|FAIL TIM-001|
|alns|YES|YES shared native operator|YES shared native operator|YES internal licensed|FAIL TIM-001|
|ga|YES|YES shared native operator|YES shared native operator|YES internal licensed|FAIL TIM-001|
|pso|YES|YES shared native operator|YES shared native operator|YES internal licensed|FAIL TIM-001|

证据逐算法见CAPABILITY_EVIDENCE.json、CODE_PATH_AUDIT.csv及TEST_RESULTS.json；静态原件另存CAPABILITY_MATRIX_STATIC.md。
FCFS仅保留图定运行/停站时长下限的传播，不主动压缩或换序。MIP直接优化整数到发变量，不是连续实数时间模型；Hierarchy的实际窗口MIP继承这一能力，窗口外冻结。五启发式通过共享压缩/传播优化时刻；GA/PSO连续优先级向量不是到发时刻变量。
共享算子合法见证：停站600→360秒，运行600→549秒、1200→1098秒，压缩后重新传播并通过产品及另写checker；五算法均复现。Hierarchy 31站窗口存在内部改善5400秒（该合成实例的累计出发延误变化），窗口外逐事件保持，不作为性能排名。
MIP/Hierarchy允许的时刻可行域与FCFS、启发式可达集合不同：FCFS额外保留图定时长；启发式保留候选地板及额外理论停止条件；Hierarchy增加窗口外冻结；统一接口不等于相同搜索空间。
产品内部和公开最终门调用同一个validate_ttr。另写checker不调用生产graph/validator，目标独立计算，但两者共同依赖同一ProblemSpec，不构成真实物理模型或编译器的双重认证。
所有正常受测返回均满足下限、floor、冻结、资源及目标合同；TIM-001是异常事务缺陷，不能因正常测试通过而忽略。生产版仍FAIL，隔离补丁绿灯不能改写生产结果。
