# 静态能力矩阵（动态证据另列）

|算法|时间传播/优化|主动停站压缩|主动区间压缩|主动调序|边界|
|---|---|---|---|---|---|
|fcfs|保留图定时长的约束传播|无可达主动压缩调用|无可达主动压缩调用|不支持P_ORDER|solver/fcfs_scheduler.py:18—36；是否有实际改善待测|
|mip|整数arrival/departure变量直接优化|变量通过共享dwell边允许缩短|变量通过共享run边允许缩短|固定资源队列，无顺序二元变量|solver/mip_scheduler.py:26—170；是否有实际改善待测|
|max-delay-first|试探复制、两压缩、传播、目标严格改善接受|compress_stop_redundancy|compress_section_redundancy|try_reorder，仅许可站|solver/max_delay_first_scheduler.py:59—128；是否有实际改善待测|
|hierarchical|FCFS基线+完整模型内窗口冻结MIP|窗口MIP约束下允许|窗口MIP约束下允许|不支持P_ORDER|railway_agent/hierarchical_scheduler.py:61—188；是否有实际改善待测|
|ils|ISC+local_search+perturb+Metropolis+最好解|apply_isc_compression→compress_stop_redundancy|apply_isc_compression→compress_section_redundancy|_train_reorder/_perturb→try_reorder|solver/ils_scheduler.py:81—178；是否有实际改善待测|
|alns|ISC+destroy/repair+传播+Metropolis+最好解|ISC及_reinsert_train|ISC及_reinsert_train|_reinsert_train→_swap_order_quick→try_reorder|solver/alns_scheduler.py:152—257；是否有实际改善待测|
|ga|ISC+_decode+_evaluate+最好解|初始及_decode中ISC|初始及_decode中ISC|_reorder_by_priority→_swap_order→try_reorder|solver/ga_scheduler.py:98—188；是否有实际改善待测|
|pso|ISC+粒子_decode+_evaluate+最好解|初始及_decode中ISC|初始及_decode中ISC|_decode单轮邻对→_swap_order→try_reorder|solver/pso_scheduler.py:97—184；是否有实际改善待测|

MIP直接整数到发变量，不应称为连续实数时间模型；五启发式没有连续时间搜索变量，优先级向量也不是到发时间变量。FCFS保留计划时长的是下限，不保证拥挤或图定下界约束下每一段实际时长严格等于图定。
独立性：生产传播器构图与validator分离，但Base内部及公开入口均调用同一validate_ttr。动态审计将使用另写的直接不等式checker与手算目标，不能把重复调用产品validator称作两套证明。
MIP固定顺序共享硬约束；启发式可能保留候选时刻地板及理论压缩停止条件，故可达时刻集合不是完整整数可行域；FCFS为更严格保留时长子空间；Hierarchy为额外窗口冻结子空间。
最优性仅根据实际后端状态/界及gap证明解释为给定固定队列整数模型最优；本任务不做算法全局最优或性能排名声明。
