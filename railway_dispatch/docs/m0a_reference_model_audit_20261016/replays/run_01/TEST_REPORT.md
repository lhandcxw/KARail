# M0-A离线测试与复现

日期2026-10-16。测试数18，通过状态True。总体DIAGNOSIS_COMPLETE。该结果不代表旧完整实验或八产品求解器的新一轮全量验收。

## 本次实际命令

|阶段|退出码|耗时秒|命令|
|---|---|---|---|
|capture|0|3.13|E:\Anaconda3\envs\lh\python.exe -B D:\my-project\railway_dispatch\docs\m0a_reference_model_audit_20261016\capture_baseline.py|
|diagnosis|0|20.228|E:\Anaconda3\envs\lh\python.exe -B D:\my-project\railway_dispatch\docs\m0a_reference_model_audit_20261016\audit.py|
|tests|0|2.592|E:\Anaconda3\envs\lh\python.exe -B D:\my-project\railway_dispatch\docs\m0a_reference_model_audit_20261016\test_reference.py|
|protection|0|2.873|E:\Anaconda3\envs\lh\python.exe -B D:\my-project\railway_dispatch\docs\m0a_reference_model_audit_20261016\capture_baseline.py --verify|


## 实际unittest输出

```text
test_F1_section_inversion_rejected (__main__.ReferenceTests) ... ok
test_F2_legal_following_overlapping_section (__main__.ReferenceTests) ... ok
test_F3_observed_station_relation_not_permission (__main__.ReferenceTests) ... ok
test_F4_boundary_separate_and_internal_node_missing (__main__.ReferenceTests) ... ok
test_actual_D0_reproduction_and_positive_components (__main__.ReferenceTests) ... ok
test_actual_statistics_and_station_pair_categories (__main__.ReferenceTests) ... ok
test_all_actual_resource_certificates_and_minimality (__main__.ReferenceTests) ... ok
test_checker_does_not_call_graph_or_closure (__main__.ReferenceTests) ... ok
test_empirical_runtime_minima_match_csv_without_certifying (__main__.ReferenceTests) ... ok
test_experimental_matrix_rechecked_and_bounds (__main__.ReferenceTests) ... ok
test_fingerprint_changes_with_hard_constraint (__main__.ReferenceTests) ... ok
test_finite_time_coverage_no_early_and_arrival_policy (__main__.ReferenceTests) ... ok
test_interval_coloring_matches_peak_and_certificate (__main__.ReferenceTests) ... ok
test_resource_policy_not_infinite_and_new_overlap_rejected (__main__.ReferenceTests) ... ok
test_row_reordering_invariant (__main__.ReferenceTests) ... ok
test_through_point_not_physical_occupancy_proof (__main__.ReferenceTests) ... ok
test_ties_are_not_broken_by_train_identifier (__main__.ReferenceTests) ... ok
test_train_rename_invariant (__main__.ReferenceTests) ... ok

----------------------------------------------------------------------
Ran 18 tests in 2.388s

OK
```

## 可重复运行

Windows PowerShell，Python为本机已核验环境。下面输出到新的版本子目录；若该目录已有运行记录则拒绝覆盖，换一个目录名。

```powershell
& 'E:/Anaconda3/envs/lh/python.exe' -B 'D:/my-project/railway_dispatch/docs/m0a_reference_model_audit_20261016/run_all.py' --output 'D:/my-project/railway_dispatch/docs/m0a_reference_model_audit_20261016/replays/run_02'
```

运行入口先记录输入和环境，再执行诊断、测试、保护复核并生成报告。文献原件保存在主审计目录，不在每次复跑重新联网。所有新增测试在本审计目录，未写入旧tests。完整最早时刻在EARLIEST_SCHEDULES.json.gz；每个情形有模型指纹。资源分配证书及全部正权分量单列。

## 断言与失败处理

F1区间反序拒绝；F2允许符合端点时距的跟随重叠；F3保留G1289/G349既有关系但实际许可UNVERIFIED，新增关系拒绝；F4边界单列，缺内部节点NEED_MORE_DATA。区段平局不可用ID破局。直接检查器不调用闭包/建图器；构造器与检查器在实现上分开。

数据恒等/计数不符、检查器拒绝构造解、证书环不闭合、资源区间重叠、保护哈希变化都会导致非零退出码。本次退出码和记录以上表为准。正权环仅证明指定合同无解；没有用超时推断无解。

生产D0另与当前earliest_times及独立validate_ttr逐事件比对；这只用于精确复现旧合同，不替代M0-A独立直接检查。原始计数和数值均由数据计算，测试中的预期值为方案验收断言，不参与生成结果。
