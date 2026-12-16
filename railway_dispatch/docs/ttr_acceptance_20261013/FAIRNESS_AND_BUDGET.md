# 分组公平性、目标与预算声明

日期：2026-10-13。产品提交：`ff0d9d32fb92989e7909698ec50b55715a842b56`。模型版本：`ttr_macroscopic_constraints_20261013_v1`。

正式性能排名按用户选择暂停。已执行的是功能矩阵：真实147数据无扰动/600秒扰动×三目标×八算法，48调用；相同显式180秒间隔、60秒停站标定基数、模型指纹 `645bade515f496044424aa7437429778eeedf8ae0b36f729e9446da3a77f09f0`、seed11和5秒算法预算。默认120秒Profile诊断独立标识，不混入该矩阵。

| 算法 | 搜索空间组 | P_ORDER |
| --- | --- | --- |
| fcfs | FIXED_ORDER_PRESERVE_PLANNED_DURATIONS | UNSUPPORTED |
| mip | FIXED_ORDER_FULL_TIMING_MODEL | UNSUPPORTED |
| max-delay-first | FIXED_ORDER_HEURISTIC_TIMING | LICENSED_LOCAL_HEURISTIC_SYNTHETIC_TESTS_ONLY |
| hierarchical | FIXED_ORDER_HIERARCHICAL_WINDOW_AND_SELECTION | UNSUPPORTED |
| ils | FIXED_ORDER_HEURISTIC_TIMING | LICENSED_LOCAL_HEURISTIC_SYNTHETIC_TESTS_ONLY |
| alns | FIXED_ORDER_HEURISTIC_TIMING | LICENSED_LOCAL_HEURISTIC_SYNTHETIC_TESTS_ONLY |
| ga | FIXED_ORDER_HEURISTIC_TIMING | LICENSED_LOCAL_HEURISTIC_SYNTHETIC_TESTS_ONLY |
| pso | FIXED_ORDER_HEURISTIC_TIMING | LICENSED_LOCAL_HEURISTIC_SYNTHETIC_TESTS_ONLY |


P_FIXED硬约束和指标一致不等于搜索空间相同：FCFS额外保持原时长，Hierarchical存在冻结窗口与候选选择，MIP只对给定固定序时刻模型证明最优，其余五个启发式执行局部搜索。P_ORDER仅在显式合成许可/不同轨道Fixture验证五启发式×三目标；FCFS/MIP/Hierarchical明确UNSUPPORTED，不纳入灵活排序有效组。两车独立枚举不是147车完整灵活空间Oracle。

目标：TD=sum全部节点发车延误；max=max节点发车延误；min_avg_delay=sum每车最大节点延误/固定输入车数。全部从实际时刻独立重算。未将兼容avg_delay字段冒充第三目标。旧Portfolio/实验模型版本继续隔离。

公共预算起点已前移到调用原生算法之前，包含原生对象构造、初始时刻表、MIP建模；分层剩余子预算与子构造时间也计入，避免重复扣减。原生直接类调用仍按其内部起点，不用于本轮公共入口预算比较。配置适配、公共问题编译/权威基线准备、最终验证与结果序列化在完整流水线另计。

| 算法 | 完整墙钟秒 | 准备秒 | 算法/适配秒 | 最终验证/序列化秒 | 状态 |
| --- | --- | --- | --- | --- | --- |
| fcfs | 1.980 | 0.394 | 1.153 | 0.413 | VALID_MACRO_MODEL |
| mip | 2.135 | 0.375 | 1.329 | 0.412 | OPTIMAL_FIXED_ORDER |
| max-delay-first | 6.529 | 0.379 | 5.703 | 0.427 | FEASIBLE_TIMEOUT |
| hierarchical | 3.929 | 0.381 | 3.083 | 0.446 | OPTIMAL_RESTRICTED_FIXED_ORDER |
| ils | 1.999 | 0.366 | 1.193 | 0.410 | VALID_MACRO_MODEL |
| alns | 6.518 | 0.378 | 5.698 | 0.411 | FEASIBLE_TIMEOUT |
| ga | 6.492 | 0.369 | 5.682 | 0.420 | FEASIBLE_TIMEOUT |
| pso | 6.495 | 0.384 | 5.678 | 0.412 | FEASIBLE_TIMEOUT |


还保留configuration_wrapper时间，完整外部墙钟另含调用返回及记录开销，完整48行精度见JSON。协作式检查不能抢占构造、验证或原生阶段；strict_real_time_deadline_enforced=false。这不是严格实时调度验收通过，部分完整调用仍超过5秒。

构造反例：FCFS原生构造延迟25ms，算法预算10ms，新入口返回NO_SOLUTION_FOUND；该测试用于检查初始化不被预算漏计，不能当作最坏运行时间证明。统计、种子、预算和MIP证明范围均可审计，未声称任何算法性能优于另一算法。
