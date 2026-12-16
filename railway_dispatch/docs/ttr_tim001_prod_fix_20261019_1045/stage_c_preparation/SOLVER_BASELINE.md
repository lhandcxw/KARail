# 已受测求解器基线

任务TTR-TIM001-PROD-FIX-01，SOLVER_ACCEPTANCE.json=PASS后生成。本文件只冻结声明能力与受测宏观合同，不认证任意输入或现场物理模型。

分支codex/ttr-solvers-correctness-20261013；HEAD 9301b066d1c257e6fd71424c78d31cd9879d3589；包含既有未提交改动，HEAD本身不足以重建现场文件。源码清单见../SOURCE_HASHES_AFTER.json；既有全文件清单见../PROTECTED_FILES_BEFORE.json，base.py授权差异见../AUTHORIZED_PATCH.json。
base.py=40373bytes，SHA256 211c825494a92bb73097679e8ded5d7273fee7ed98fb4de021df44033100cdbc。合同标识来自solver/contract.py：ttr_macroscopic_constraints_20261013_v1，未修改该标识。

|公开算法ID|传播与主动调时|主动局部压缩|调序|profile|
|---|---|---|---|---|
|fcfs|固定序传播，停站/运行下限额外保留计划时长|无|无|P_FIXED|
|mip|到达/出发整数变量，在声明界内优化|可由时间变量缩短停站/区间；无启发式压缩算子|无|P_FIXED|
|hierarchical|FCFS全模型基线，窗口内MIP，窗外冻结，完整合并检查|窗口内时间优化|无|P_FIXED|
|max-delay-first|共享传播与局部时间操作|停站、区间|许可站局部换序，下游继承|P_FIXED/P_ORDER|
|ils|局部搜索/扰动与共享传播|停站、区间|同上|P_FIXED/P_ORDER|
|alns|破坏/修复与共享传播|停站、区间|同上|P_FIXED/P_ORDER|
|ga|优先级编码解码到显式资源队列与共享时间操作|停站、区间|同上|P_FIXED/P_ORDER|
|pso|优先级向量解码到显式资源队列与共享时间操作|停站、区间|同上|P_FIXED/P_ORDER|

GA/PSO优先级不是连续到发时间变量；编码到队列是多对一映射。许可局部换序不等于每站任意独立排序，亦不是整条走廊全列车单一全局排列。边界无共同进入资源时仍锚定编译顺序。证据：../joint、../order、../tests与旧审计CODE_PATH_AUDIT.md。

目标均使用发车延误秒：总目标为所有记录事件非负发车延误之和；最大目标为其最大值；平均目标为固定参与列车各自最大非负发车延误的平均，含零延误列车。见CONSTRAINT_TRACEABILITY.csv与../targeted中24个OBJ独立重算证据。

TIM-001：仅try_reorder增加普通Exception恢复时刻和.orders后裸raise。最小反例补丁前红灯、补丁后2次绿灯；原RuntimeError实例、traceback故障帧保留。没有扩展到BaseException或任意外部副作用事务。../TIM001_REPRO_BEFORE.json、../TIM001_REGRESSION_AFTER.json、../PRODUCTION_PATCH.diff。

原194项=191PASS、3UNSUPPORTED_AS_DECLARED；仅五个J08V从FAIL转PASS。旧核心16PASS，顺序41PASS；后者有1项仍读取历史对照记录，并非新跑全项目历史实验。Gate4另重跑53项=50PASS、3UNSUPPORTED，单列统计不当成194内新增独立用例。HiGHS/CBC实际后端用例通过。没有性能排名或新调参。

差异保留：FCFS保留计划时长作为下限，不意味着每个实现时长恒等于计划；启发式局部算子有额外理论压缩阈值，可能达不到ProblemSpec可行域内所有时间；MIP与启发式搜索空间不完全相同；Hierarchical的窗口限制不提供全模型最优性证明。只在后端已给出并验证的界/状态下声明对应受限模型最优性。

未建立：真实闭塞、进路、方向可用股道、具体物理股道分配和物理越行安全认证。产品内部与最终校验共用validate_ttr，审计独立checker虽实现分离仍共享ProblemSpec；模型/编译错误须由阶段C外部手算判据检查。既有容量F/C/J研究尚未迁移生产，本轮不改变该状态。
