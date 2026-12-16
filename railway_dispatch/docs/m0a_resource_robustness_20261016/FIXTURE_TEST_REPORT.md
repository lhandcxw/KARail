# 第二轮永久审计测试报告

日期2026-10-16；22项通过，失败0，错误0，跳过0。原始日志fixtures.log，机器结果FIXTURE_RESULT.json。

|序号|测试|
|---|---|
|1|test_01_illegal_section_inversion|
|2|test_02_legal_following_with_section_time_overlap|
|3|test_03_all_66_and_6_original_relations_accepted|
|4|test_04_new_station_relation_rejected|
|5|test_05_extended_stop_overlap_rejected_and_propagated|
|6|test_06_positive_through_clearance_and_half_open_boundary|
|7|test_07_zero_clearance_is_point_only_not_occupancy_certification|
|8|test_08_distinct_resources_do_not_add_mutual_exclusion|
|9|test_09_departure_only_floor_does_not_shift_arrival|
|10|test_10_frozen_arrival_contradiction_complete_positive_cycle|
|11|test_11_structural_positive_cycle_scope|
|12|test_12_exhaustive_small_integer_oracle|
|13|test_13_fixed_contract_row_reordering_and_id_rename|
|14|test_14_color_label_permutations_deduplicated|
|15|test_15_internal_missing_node_rejected|
|16|test_16_tied_section_order_not_invented|
|17|test_17_boundary_and_minute_precision_evidence|
|18|test_18_direct_validator_never_calls_graph_or_closure|
|19|test_19_run_plan_cannot_recover_downstream_delay|
|20|test_20_unknown_resources_and_incomplete_parameters_not_certified|
|21|test_21_nonfinite_and_missing_times_rejected|
|22|test_22_matrix_and_resource_freeze_evidence|

小整数穷举Fixture独立枚举完整候选盒，用直接Validator筛选，再验证每个分量及TD最小；不是用闭包复制一份实现互相对照。直接Validator隔离测试将图构造与闭包调用替换为异常，检查仍通过。同合同重命名/行重排检查完整受扰时刻表逐事件相等，并非只对无扰动TD=0作形式对照。

开发阶段首轮测试名称断言误用SECTION_INVERSION，实际拒绝标签为SECTION_ORDER_INVERSION。已更正新增测试；首轮Validator当时已拒绝，生产和第一轮代码未改。

在PowerShell、已存在的Python环境中，使用下列入口。新复跑目录必须尚不存在，不安装依赖，不覆盖历史结果：

```powershell
& 'E:/Anaconda3/envs/lh/python.exe' -B 'D:/my-project/railway_dispatch/docs/m0a_resource_robustness_20261016/run_all.py' --output 'D:/my-project/railway_dispatch/docs/m0a_resource_robustness_20261016/replays/run_02'
```

仅重跑Fixture可执行同目录test_robustness.py；其全矩阵证据测试依赖已生成RUN_SUMMARY.json。完整验收不接受该项跳过。生产既有tests不在本次执行范围。
