# 最终发现与边界

ORD-001（P0）：原反例 B006 复现；当前 P1-T01/06/07/11 拒绝。产品变更仅 validator，补充无共同前序的边界锚定与独立时刻重建转换。

ORD-002（P2）：新增五原生换序能力专项，禁用算子时因 QUEUE_UNCHANGED 失败；正向五见证及 seed 重复通过。原有测试未删除或弱化，新回归脚本保存在任务目录。

当前未发现有受测证据支撑的本补丁新增回归失败。全项目验收仍 PARTIAL_BLOCKED：以下既有非通过逐项与修改前基线相同，不在本任务书授权范围内修改。

## 既有失败、环境阻塞、非自动测试

1. `BLOCKED_ENVIRONMENT` — `docs/m0a_real_track_capacity_audit_20261016/test_capacity.py` / `setUpClass (isolated_existing_tests.CapacityTests)`: ModuleNotFoundError: No module named 'openpyxl'。前后相同；证据 `related_baseline\RB02.json`、`related_after\RA02.json`。

2. `FAIL` — `experiments/exp3/tests/test_remediation.py` / `test_zero_delay_tped_med_zero`: AssertionError。前后相同；证据 `related_baseline\RB06.json`、`related_after\RA06.json`。

3. `FAIL` — `experiments/exp3/tests/test_remediation.py` / `test_validator_positive_negative`: AssertionError。前后相同；证据 `related_baseline\RB06.json`、`related_after\RA06.json`。

4. `BLOCKED_ENVIRONMENT` — `experiments/exp4/tests/test_f2_inject_golden.py` / `test_golden_qualify`: FileNotFoundError: [Errno 2] No such file or directory: 'D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch\\experiments\\exp3\\results\\validation\\exp3_validation_1785747812\\raw\\raw.jsonl'。前后相同；证据 `related_baseline\RB07.json`、`related_after\RA07.json`。

5. `BLOCKED_ENVIRONMENT` — `experiments/exp4/tests/test_f2_inject_golden.py` / `test_single_defect_criterion`: FileNotFoundError: [Errno 2] No such file or directory: 'D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch\\experiments\\exp3\\results\\validation\\exp3_validation_1785747812\\raw\\raw.jsonl'。前后相同；证据 `related_baseline\RB07.json`、`related_after\RA07.json`。

6. `BLOCKED_ENVIRONMENT` — `experiments/tii_experiments/exp2_solver_recommendation/tests/test_data_isolation_v9.py` / `module_import`: FileNotFoundError: [Errno 2] No such file or directory: '/nfs01/projects/52702889/s120252227371/my-project\\railway_dispatch\\knowledge\\portfolio\\benchmark_results_exp2_v9_salvaged.json'。前后相同；证据 `related_baseline\RB10.json`、`related_after\RA10.json`。

7. `BLOCKED_ENVIRONMENT` — `experiments/tii_experiments/exp2_solver_recommendation/tests/test_metrics_v9.py` / `module_import`: ModuleNotFoundError: No module named 'metrics_v9'。前后相同；证据 `related_baseline\RB11.json`、`related_after\RA11.json`。

8. `BLOCKED_ENVIRONMENT` — `experiments/tii_experiments/exp2_solver_recommendation/tests/test_planner_schema_v9.py` / `module_import`: ModuleNotFoundError: No module named 'planner_schema_v9'。前后相同；证据 `related_baseline\RB12.json`、`related_after\RA12.json`。

9. `FAIL` — `experiments/tii_experiments/exp2_solver_recommendation/tests/test_scenario_type_v9.py` / `test_fcfs_quick_scenario_type_spy`: UnicodeDecodeError: 'gbk' codec can't decode byte 0x80 in position 35: illegal multibyte sequence。前后相同；证据 `related_baseline\RB13.json`、`related_after\RA13.json`。

10. `BLOCKED_ENVIRONMENT` — `experiments/tii_experiments/exp2_solver_recommendation/tests/test_split_v9.py` / `module_import`: FileNotFoundError: [Errno 2] No such file or directory: '/nfs01/projects/52702889/s120252227371/my-project\\railway_dispatch\\experiments\\tii_experiments\\exp2_solver_recommendation\\config\\split_manifest_v9.json'。前后相同；证据 `related_baseline\RB14.json`、`related_after\RA14.json`。

11. `BLOCKED_ENVIRONMENT` — `experiments/tii_experiments/exp3_multisolver_v2/tests/test_adapter.py` / `module_import`: ModuleNotFoundError: No module named 'planner_adapter'。前后相同；证据 `related_baseline\RB15.json`、`related_after\RA15.json`。

12. `BLOCKED_ENVIRONMENT` — `experiments/tii_experiments/exp3_multisolver_v2/tests/test_cost_model.py` / `module_import`: ModuleNotFoundError: No module named 'replay_engine'。前后相同；证据 `related_baseline\RB16.json`、`related_after\RA16.json`。

13. `BLOCKED_ENVIRONMENT` — `experiments/tii_experiments/exp3_multisolver_v2/tests/test_data_isolation.py` / `isolated_existing_tests.TestKNNIsolation.test_no_portfolio_knn_string_in_src`: FileNotFoundError: [WinError 3] 系统找不到指定的路径。: '/nfs01/projects/52702889/s120252227371/my-project\\railway_dispatch/experiments/tii_experiments/exp3_multisolver_v2\\src'。前后相同；证据 `related_baseline\RB17.json`、`related_after\RA17.json`。

14. `BLOCKED_ENVIRONMENT` — `experiments/tii_experiments/exp3_multisolver_v2/tests/test_data_isolation.py` / `isolated_existing_tests.TestKNNIsolation.test_src_no_knn_import`: FileNotFoundError: [WinError 3] 系统找不到指定的路径。: '/nfs01/projects/52702889/s120252227371/my-project\\railway_dispatch/experiments/tii_experiments/exp3_multisolver_v2\\src'。前后相同；证据 `related_baseline\RB17.json`、`related_after\RA17.json`。

15. `BLOCKED_ENVIRONMENT` — `experiments/tii_experiments/exp3_multisolver_v2/tests/test_data_isolation.py` / `isolated_existing_tests.TestKNNIsolation.test_src_no_lib_shared_import`: FileNotFoundError: [WinError 3] 系统找不到指定的路径。: '/nfs01/projects/52702889/s120252227371/my-project\\railway_dispatch/experiments/tii_experiments/exp3_multisolver_v2\\src'。前后相同；证据 `related_baseline\RB17.json`、`related_after\RA17.json`。

16. `BLOCKED_ENVIRONMENT` — `experiments/tii_experiments/exp3_multisolver_v2/tests/test_data_isolation.py` / `isolated_existing_tests.TestKNNIsolation.test_tests_no_knn_import`: FileNotFoundError: [WinError 3] 系统找不到指定的路径。: '/nfs01/projects/52702889/s120252227371/my-project\\railway_dispatch/experiments/tii_experiments/exp3_multisolver_v2\\tests'。前后相同；证据 `related_baseline\RB17.json`、`related_after\RA17.json`。

17. `BLOCKED_ENVIRONMENT` — `experiments/tii_experiments/exp3_multisolver_v2/tests/test_data_isolation.py` / `isolated_existing_tests.TestNoProductionSolverCall.test_no_scheduler_import`: FileNotFoundError: [WinError 3] 系统找不到指定的路径。: '/nfs01/projects/52702889/s120252227371/my-project\\railway_dispatch/experiments/tii_experiments/exp3_multisolver_v2\\src'。前后相同；证据 `related_baseline\RB17.json`、`related_after\RA17.json`。

18. `BLOCKED_ENVIRONMENT` — `experiments/tii_experiments/exp3_multisolver_v2/tests/test_data_isolation.py` / `isolated_existing_tests.TestNoTestEffectivenessAccess.test_does_not_read_exp2_test_results`: FileNotFoundError: [WinError 3] 系统找不到指定的路径。: '/nfs01/projects/52702889/s120252227371/my-project\\railway_dispatch/experiments/tii_experiments/exp3_multisolver_v2\\src'。前后相同；证据 `related_baseline\RB17.json`、`related_after\RA17.json`。

19. `BLOCKED_ENVIRONMENT` — `experiments/tii_experiments/exp3_multisolver_v2/tests/test_data_isolation.py` / `isolated_existing_tests.TestNoTestEffectivenessAccess.test_src_does_not_read_test_metrics`: FileNotFoundError: [WinError 3] 系统找不到指定的路径。: '/nfs01/projects/52702889/s120252227371/my-project\\railway_dispatch/experiments/tii_experiments/exp3_multisolver_v2\\src'。前后相同；证据 `related_baseline\RB17.json`、`related_after\RA17.json`。

20. `BLOCKED_ENVIRONMENT` — `experiments/tii_experiments/exp3_multisolver_v2/tests/test_gate_negative_paths.py` / `module_import`: ModuleNotFoundError: No module named 'replay_engine'。前后相同；证据 `related_baseline\RB18.json`、`related_after\RA18.json`。

21. `BLOCKED_ENVIRONMENT` — `experiments/tii_experiments/exp3_multisolver_v2/tests/test_input_contract.py` / `module_import`: ModuleNotFoundError: No module named 'audit_inputs'。前后相同；证据 `related_baseline\RB19.json`、`related_after\RA19.json`。

22. `BLOCKED_ENVIRONMENT` — `experiments/tii_experiments/exp3_multisolver_v2/tests/test_l3_smoke.py` / `module_import`: ModuleNotFoundError: No module named 'planner_adapter'。前后相同；证据 `related_baseline\RB20.json`、`related_after\RA20.json`。

23. `BLOCKED_ENVIRONMENT` — `experiments/tii_experiments/exp3_multisolver_v2/tests/test_manifest_integrity.py` / `setUpClass (isolated_existing_tests.TestManifestIntegrity)`: FileNotFoundError: [WinError 3] 系统找不到指定的路径。: '/nfs01/projects/52702889/s120252227371/my-project\\railway_dispatch/experiments/tii_experiments/exp3_multisolver_v2\\results'。前后相同；证据 `related_baseline\RB21.json`、`related_after\RA21.json`。

24. `BLOCKED_ENVIRONMENT` — `experiments/tii_experiments/exp3_multisolver_v2/tests/test_metrics_exp3.py` / `module_import`: ModuleNotFoundError: No module named 'replay_engine'。前后相同；证据 `related_baseline\RB22.json`、`related_after\RA22.json`。

25. `BLOCKED_ENVIRONMENT` — `experiments/tii_experiments/exp3_multisolver_v2/tests/test_result_schema.py` / `module_import`: ModuleNotFoundError: No module named 'replay_engine'。前后相同；证据 `related_baseline\RB23.json`、`related_after\RA23.json`。

26. `BLOCKED_ENVIRONMENT` — `experiments/tii_experiments/exp4_closed_loop/tests/test_evaluation.py` / `module_import`: ModuleNotFoundError: No module named 'evaluation'。前后相同；证据 `related_baseline\RB24.json`、`related_after\RA24.json`。

27. `BLOCKED_ENVIRONMENT` — `experiments/tii_experiments/exp4_closed_loop/tests/test_preflight.py` / `setUpClass (isolated_existing_tests.TestDataContract)`: FileNotFoundError: [Errno 2] No such file or directory: '/nfs01/projects/52702889/s120252227371/my-project/railway_dispatch\\experiments/tii_experiments/exp3_multisolver_v2\\results/20260721_115007/results_test.json'。前后相同；证据 `related_baseline\RB25.json`、`related_after\RA25.json`。

28. `BLOCKED_ENVIRONMENT` — `experiments/tii_experiments/exp4_closed_loop/tests/test_preflight.py` / `setUpClass (isolated_existing_tests.TestManualMetricRecalculation)`: FileNotFoundError: [Errno 2] No such file or directory: '/nfs01/projects/52702889/s120252227371/my-project/railway_dispatch\\experiments/tii_experiments/exp3_multisolver_v2\\results/20260721_115007/results_test.json'。前后相同；证据 `related_baseline\RB25.json`、`related_after\RA25.json`。

29. `BLOCKED_ENVIRONMENT` — `experiments/tii_experiments/exp4_closed_loop/tests/test_preflight.py` / `isolated_existing_tests.TestSHAVerification.test_benchmark_sha`: FileNotFoundError: [Errno 2] No such file or directory: '/nfs01/projects/52702889/s120252227371/my-project/railway_dispatch\\knowledge/portfolio/benchmark_results_exp2_v9_salvaged.json'。前后相同；证据 `related_baseline\RB25.json`、`related_after\RA25.json`。

30. `BLOCKED_ENVIRONMENT` — `experiments/tii_experiments/exp4_closed_loop/tests/test_preflight.py` / `isolated_existing_tests.TestSHAVerification.test_exp3_results_sha`: FileNotFoundError: [Errno 2] No such file or directory: '/nfs01/projects/52702889/s120252227371/my-project/railway_dispatch\\experiments/tii_experiments/exp3_multisolver_v2\\results/20260721_115007/results_test.json'。前后相同；证据 `related_baseline\RB25.json`、`related_after\RA25.json`。

31. `BLOCKED_ENVIRONMENT` — `experiments/tii_experiments/exp4_closed_loop/tests/test_preflight.py` / `setUpClass (isolated_existing_tests.TestTimeoutConstruction)`: FileNotFoundError: [Errno 2] No such file or directory: '/nfs01/projects/52702889/s120252227371/my-project/railway_dispatch\\experiments/tii_experiments/exp2_solver_recommendation\\results/v9/handoff/planner_decisions_exp3_input.json'。前后相同；证据 `related_baseline\RB25.json`、`related_after\RA25.json`。

32. `NOT_RUN` — `experiments/tii_experiments/portfolio_expansion_v2/tests/test_process_worker.py` / `module_top_level`: 0 top-level assertions executed; no automated main() benchmark invocation。前后相同；证据 `related_baseline\RB28.json`、`related_after\RA28.json`。

上述错误不凭报错数量推定严重级别。openpyxl 未安装、硬编码 Linux 路径和历史文件缺失是环境/夹具阻塞；exp3 两个断言及 Windows GBK 读取问题为已复现的既有失败，需独立整改范围。test_process_worker.py 仅有 main() 手工基准驱动，无自动测试断言，未启动已暂停的历史性能实验，记录 NOT_RUN；四个显式 archive/failed_round 测试不在当前回归集，见 inventory。

真实站场进路/越行 NOT_ESTABLISHED。站内不同宏观平台及 non_conflicting_routes=True 不能代替实际进路证明；不主张全输入正确性、任意实例换序成功或全局最优。

## 输入与固定队列差异

147车、1485个事件、1338条相邻运行边、12个资源：原始 CSV 事件/路径与当前编译一致，独立 Kahn 重建队列与 spec.orders() 一致。但10个资源的原始逐段发车排序与编译固定队列不同，共326个车对关系差异。现有编译策略是进入资源优先约束+到达时刻稳定排序，P_FIXED 保持的是该编译合同。是否更改为另一种基础 TTR 建模口径需另立任务，本轮未改编译器或数据。证据 phase3/input_mapping.json。

## 辅助程序问题（不计产品缺陷）

B008 MagicMock序列化递归、P101裁剪fixture残留约束、临时哈希脚本GBK读取、P304对SystemExit(0)的初始误分类均已在辅助脚本中更正，原日志保留。RS01/RS02证明P4静态脚本原样退出0且检查通过。所有计数以 related_comparison_final.json 为准。
