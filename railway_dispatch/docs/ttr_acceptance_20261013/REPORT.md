# 四项收敛验收结果

日期：2026-10-13。产品提交：`ff0d9d32fb92989e7909698ec50b55715a842b56`。模型版本：`ttr_macroscopic_constraints_20261013_v1`。

本轮四项交付已完成，结论限定为保守宏观研究范围的CONDITIONAL_PASS；原图兼容性诊断为INVALID，正式算法性能排名PAUSED_BY_USER，实际铁路安全未认证。

| 验收项 | 实际交付 | 结论 |
| --- | --- | --- |
| 1 原图诊断 | 两个参数Profile、95对明细、24个排序/间隔/股道/时长对照、运行CSV逐段比较 | 原图与扰动-only TD口径不一致；不改原图 |
| 2 永久回归 | 16主测试、187公开调用；48/48真实功能矩阵 | 提交版本独立导出后再次通过；测试及原始输出保留 |
| 3 公平性 | P_FIXED/P_ORDER分组、统一指纹与三目标、共同预算起点与阶段实测 | 声明完成；正式性能排名暂停；严格期限仍未实现 |
| 4 版本证据 | 产品提交ff0d9d32fb92989e7909698ec50b55715a842b56；122文件快照、环境/命令/日志/完整记录/残余清单 | 导出Git提交复跑，规范化文本哈希一致 |


重要发现：系统默认180秒间隔/120秒停站标定基数的无扰动共同下限TD为295766秒；上轮显式60秒基数为287651秒；FCFS原时长子空间为381540秒。95对变化中72对涉及共同中途区间、23对含路径边界。当前保守边界队列、禁止未知换序、180秒参数共同影响基线，不能把全部TD解释为事故新增晚点。

本轮生产代码只补充诊断、计时/搜索组元数据、预算起点以及参数注释：[timetable_diagnostics.py](D:/my-project/railway_dispatch/solver/timetable_diagnostics.py)、[base.py](D:/my-project/railway_dispatch/solver/base.py)、[hierarchical_scheduler.py](D:/my-project/railway_dispatch/railway_agent/hierarchical_scheduler.py)、[scheduler_interface.py](D:/my-project/railway_dispatch/scheduler_comparison/scheduler_interface.py)、[dispatch_env.yaml](D:/my-project/railway_dispatch/config/dispatch_env.yaml)。没有新增MIP灵活模型或全部站场进路模型，也没有重写八个算法的搜索机制。默认资源/队列可行域未改变。

Git提交还冻结了既有共享合同与实际导入依赖，包含之前未提交的必要产品变更；不能将122个快照文件全部统计为本轮新增整改。前端、旧experiments、无关历史删除和旧Portfolio权重排除在提交之外。原有工作树在该快照之外仍有用户未提交变化，不宣称整个仓库干净。

从该提交导出122文件后在独立源码根复跑：16/16主测试通过，187条公开调用归档，147车次48/48独立复检有效，输入未变化，运行期间源码未变化。Git处理CRLF/LF会改变原始字节，81个文件仅行尾不同；规范化文本哈希一致，原始数据文件未被改写。原生CBC/HiGHS×三目标的小例参照通过。

保护清单本轮有4300文件，清理前后集合与上轮4293不完全相同；本轮复核changed=0、missing=0。data/experiments/datasets/知识Portfolio原件保持。

复现入口（PowerShell，已实际运行，日志保存命令/退出码/环境）：

```powershell
& 'E:/Anaconda3/envs/lh/python.exe' -B railway_dispatch/scripts/ttr_acceptance/run_acceptance.py --include-real --budget 5 --output railway_dispatch/docs/ttr_acceptance_20261013/evidence/repeat_run
& 'E:/Anaconda3/envs/lh/python.exe' -B railway_dispatch/scripts/ttr_acceptance/verify_committed_replay.py --commit ff0d9d32fb92989e7909698ec50b55715a842b56 --include-real --output railway_dispatch/docs/ttr_acceptance_20261013/evidence/repeat_commit_replay
```

第二条在具有本轮快照清单的工作树中导出指定Git版本后运行，不依赖当前脏工作树的生产模块。独立运行导出源码本身也可使用第一条的永久入口；原始environment与命令在run_summary.json，未假定pytest或商业许可存在。

本轮新建的是聚焦永久回归，旧已删除原始输出未恢复；此前旧完整测试未全通过不能据此改写为通过。原有Word/Markdown仅记录上轮清理历史，不代表本轮测试目录状态。旧raw缺失及完整历史验收未完成，原文档保留，experiments未修改。

详细交付：[ORIGINAL_PLAN_DIAGNOSIS.md](D:/my-project/railway_dispatch/docs/ttr_acceptance_20261013/ORIGINAL_PLAN_DIAGNOSIS.md)；[FAIRNESS_AND_BUDGET.md](D:/my-project/railway_dispatch/docs/ttr_acceptance_20261013/FAIRNESS_AND_BUDGET.md)；[FAIRNESS_PROFILE_MATRIX.csv](D:/my-project/railway_dispatch/docs/ttr_acceptance_20261013/FAIRNESS_PROFILE_MATRIX.csv)；[acceptance_summary.json](D:/my-project/railway_dispatch/docs/ttr_acceptance_20261013/acceptance_summary.json)；[residual_issues.json](D:/my-project/railway_dispatch/docs/ttr_acceptance_20261013/residual_issues.json)；[replay_summary.json](D:/my-project/railway_dispatch/docs/ttr_acceptance_20261013/evidence/committed_replay/replay_summary.json)。原始JSON/日志与gzip版本存于evidence，测试源码位于tests/ttr_acceptance。

残余优先项：真实资源/参数及基准研究口径、路径边界插入策略、严格端到端期限、旧完整验收材料。MIP仍仅P_FIXED，不扩展全局最优性；本轮不进入第二部分。
